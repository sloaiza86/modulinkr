"""Comprueba el cambio de credenciales y la reanudación del reemplazo."""

import ast
import base64
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

import gateway_replacement_access as replacement
from cloud_client import CloudSettings
from setup_state import SetupError


PIN = 'SHA256:' + 'a' * 43
PREVIOUS = '02a003000001'
DEVICE = '02a003000002'
OPERATION = '1' * 32


class Server:
    fingerprint = PIN

    def __init__(self, *, change_challenge=False, expires_at=None):
        self.change_challenge = change_challenge
        self.expires_at = expires_at
        self.commands = []
        self.activated = False
        self.complete = False
        self.connects = 0
        self.ca_key = ec.generate_private_key(ec.SECP256R1())
        self.subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Recovery test CA')])
        self.ca = self.sign(self.subject, self.ca_key.public_key(), issuer=True)
        self.requests = {}
        self.challenge = None

    @contextmanager
    def connect(self):
        self.connects += 1
        yield self.run

    def sign(self, subject, public, *, issuer=False):
        now = datetime.now(UTC)
        builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(self.subject).public_key(public)
                   .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(hours=1))
                   .not_valid_after(now + timedelta(days=10))
                   .add_extension(x509.BasicConstraints(ca=issuer, path_length=None), critical=True))
        if not issuer:
            builder = builder.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        return builder.sign(self.ca_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()

    def run(self, action, program, timeout):
        assert action == 'run' and timeout > 0
        assert b'BEGIN PRIVATE KEY' not in program
        request = json.loads(ast.literal_eval(program.decode().splitlines()[0].removeprefix('REQUEST = ')))
        name, payload = request['action'], request['payload']
        assert request['mode'] in ('native', 'compose')
        self.commands.append(name)
        scope = {key: payload[key] for key in replacement._SCOPE}
        if name == 'prepare-gateway-replacement' and self.activated:
            return json.dumps({**scope, 'state': 'completed' if self.complete else 'broker_pending'}).encode()
        if name == 'prepare-gateway-replacement':
            certificates = {}
            expires_at = self.expires_at if self.expires_at is not None else int(time.time()) + 1800
            challenge = {**scope, 'expires_at': expires_at, 'nonce': 'f' * 64}
            if self.change_challenge:
                challenge['deployment_id'] = '02a003000099'
            for purpose in ('api', 'mqtt'):
                value = payload[purpose + '_csr'].encode()
                request = x509.load_pem_x509_csr(value)
                self.requests[purpose] = request
                challenge[purpose + '_csr_hash'] = hashlib.sha256(value).hexdigest()
                certificates[purpose + '_certificate'] = self.sign(request.subject, request.public_key())
                certificates[purpose + '_issuer_root'] = self.ca
            self.challenge = json.dumps(challenge, separators=(',', ':')).encode()
            return json.dumps({**scope, **certificates, 'state': 'prepared', 'expires_at': challenge['expires_at'],
                               'challenge': base64.b64encode(self.challenge).decode()}).encode()
        assert name == 'activate-gateway-replacement'
        for purpose, request in self.requests.items():
            proof = replacement._PROOF + ('gateway_' + purpose).encode() + b'\0' + self.challenge
            signature = base64.b64decode(payload[purpose + '_signature'], validate=True)
            request.public_key().verify(signature, proof, ec.ECDSA(hashes.SHA256()))
        self.activated = True
        return json.dumps({**scope, 'state': 'completed' if self.complete else 'broker_pending'}).encode()


class ExistingGatewayLineageTests(unittest.TestCase):
    def test_only_the_confirmed_chain_authorizes_a_gateway_from_an_older_backup(self):
        namespace = {'__name__': 'recovery_profile_test'}
        exec(compile(replacement._REMOTE_PROFILE, '<recovery-profile>', 'exec'), namespace)
        registry = sqlite3.connect(':memory:')
        self.addCleanup(registry.close)
        registry.executescript('''CREATE TABLE certificates(deployment_id, device_uid, purpose);
            CREATE TABLE gateway_replacements(deployment_id, previous_device_uid, device_uid, state);
            CREATE TABLE mqtt_bindings(deployment_id, device_uid, purpose, publisher_id);''')
        successor = '02a003000003'
        unrelated = '02a003000004'
        registry.executemany("INSERT INTO certificates VALUES (?, ?, 'gateway_api')",
                             [(PREVIOUS, PREVIOUS), (PREVIOUS, unrelated)])
        registry.execute("INSERT INTO mqtt_bindings VALUES (?, ?, 'gateway_mqtt', 255)", (PREVIOUS, successor))
        registry.executemany('INSERT INTO gateway_replacements VALUES (?, ?, ?, ?)', [
            (PREVIOUS, PREVIOUS, PREVIOUS, 'activated'),
            (PREVIOUS, PREVIOUS, DEVICE, 'activated'),
            (PREVIOUS, DEVICE, successor, 'activated'),
            (PREVIOUS, successor, unrelated, 'prepared'),
        ])
        lookup = namespace['current_gateway']
        self.assertEqual(lookup(registry, PREVIOUS, PREVIOUS), successor)
        self.assertEqual(lookup(registry, PREVIOUS, DEVICE), successor)
        self.assertEqual(lookup(registry, PREVIOUS, successor), successor)
        self.assertIsNone(lookup(registry, PREVIOUS, unrelated))
        self.assertIsNone(lookup(registry, unrelated, PREVIOUS))

        with registry:
            registry.execute('UPDATE mqtt_bindings SET device_uid=?', (DEVICE,))
            self.assertIsNone(lookup(registry, PREVIOUS, PREVIOUS))
            registry.execute('UPDATE mqtt_bindings SET device_uid=?', (successor,))
            registry.execute('DELETE FROM gateway_replacements WHERE device_uid=?', (DEVICE,))
            self.assertIsNone(lookup(registry, PREVIOUS, PREVIOUS))

    def test_lookup_requests_the_current_holder_through_the_checked_profile(self):
        @contextmanager
        def connect():
            yield command

        def command(action, program, timeout):
            self.assertEqual(action, 'run')
            request = json.loads(ast.literal_eval(program.decode().splitlines()[0].removeprefix('REQUEST = ')))
            self.assertEqual(request, {'action': 'profile', 'mode': 'compose', 'payload': {
                'mode': 'compose', 'deployment_id': PREVIOUS, 'backup_device_uid': PREVIOUS,
                'gateway_origin': 'https://gateway.test', 'server_host': 'server.test',
            }})
            return json.dumps({'device_uid': DEVICE}).encode()

        remote = Server()
        remote.connect = connect
        self.assertEqual(replacement.current_gateway_for_backup(
            remote, 'compose', PREVIOUS, PREVIOUS, origin='https://gateway.test', server_host='server.test'), DEVICE)

    def test_radio_session_reservation_uses_only_the_pinned_server_command(self):
        body = {'installation_id': 'a' * 32, 'request_id': 'b' * 32, 'minimum_boot': 8}
        reply = dict(deployment_id=PREVIOUS, device_uid=DEVICE, installation_id=body['installation_id'],
                     request_id=body['request_id'], first_boot=9, last_boot=264)

        @contextmanager
        def connect():
            yield command

        def command(action, program, timeout):
            self.assertEqual(action, 'run')
            request = json.loads(ast.literal_eval(program.decode().splitlines()[0].removeprefix('REQUEST = ')))
            self.assertEqual(request, {'action': 'reserve-gateway-radio-sessions', 'mode': 'compose', 'payload': {
                **body, 'mode': 'restore', 'deployment_id': PREVIOUS, 'device_uid': DEVICE,
            }})
            return json.dumps(reply).encode()

        remote = Server()
        remote.connect = connect
        self.assertEqual(replacement.reserve_restored_gateway_sessions(remote, 'compose', PREVIOUS, DEVICE, body), reply)
        remote.fingerprint = 'unverified'
        with self.assertRaisesRegex(SetupError, 'setup_host_unverified'):
            replacement.reserve_restored_gateway_sessions(remote, 'compose', PREVIOUS, DEVICE, body)


class ReplacementTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.stage = Path(folder.name) / 'replacement'

    def replace(self, server, *, pin=PIN, mode='native', new_uid=DEVICE):
        return replacement.replace_gateway(server, mode, PREVIOUS, PREVIOUS, new_uid, stage=self.stage,
                                           expected_ssh_fingerprint=pin, gateway_origin='https://gateway.test',
                                           server_host='server.test', operation_id=OPERATION)

    def test_activation_snapshot_requires_the_same_deployment_before_mqtt(self):
        scope = {'deployment_id': PREVIOUS, 'device_uid': DEVICE}
        with patch.object(replacement, 'CloudClient') as client, patch.object(replacement, '_mqtt_connect') as connect:
            request = client.return_value.request
            request.side_effect = [{**scope, 'purpose':'gateway_api'}, dict(connected=True, current=True),
                                   dict(deployment_id=PREVIOUS, mtls_enabled=True),
                                   dict(deployment_id=DEVICE, changes=[])]
            with self.assertRaisesRegex(SetupError, 'gateway_replacement_verification_failed'):
                replacement._verify(self.stage, scope, None, self.stage)
            self.assertEqual(request.call_args.args, ('GET', 'node-configurations/activations'))
            client.return_value.close.assert_called_once()
            connect.assert_not_called()

    def test_restore_rejects_an_old_broker_before_connecting(self):
        scope = {'deployment_id': PREVIOUS, 'device_uid': DEVICE}
        settings = CloudSettings('https://new.test:8444/api/v1', '', '', deployment_id=PREVIOUS)
        with patch.object(replacement, 'CloudClient') as client, patch.object(replacement, '_mqtt_connect') as connect, \
                patch.object(replacement.x509, 'load_pem_x509_certificates') as load:
            client.return_value.request.side_effect = [
                {**scope, 'purpose': 'gateway_api'}, dict(connected=True, current=True),
                dict(deployment_id=PREVIOUS, mtls_enabled=True, host='old.test', port=8883, server_ca='old'),
                dict(deployment_id=PREVIOUS, changes=[])]
            with self.assertRaisesRegex(SetupError, 'gateway_replacement_verification_failed'):
                replacement._verify(self.stage, scope, settings, self.stage)
            load.assert_not_called()
            connect.assert_not_called()

    @staticmethod
    def profile(_connection, _mode, stage, scope, _origin, _host, directory):
        return stage / 'identity.json', CloudSettings('https://server.test:8444', str(directory / 'client.pem'),
                                                      str(directory / 'client.key'), deployment_id=scope['deployment_id'])

    def test_reissues_distinct_keys_and_resumes_after_broker_applies_revocation(self):
        server = Server()
        with patch.object(replacement, '_profile', side_effect=self.profile), \
                patch.object(replacement, '_verify', return_value=(self.stage / 'mqtt-connection.json', [])) as verify:
            pending = self.replace(server)
            self.assertEqual(pending['state'], 'broker_pending')
            self.assertNotIn('api_directory', pending)
            verify.assert_not_called()
            mqtt_key = (self.stage / 'mqtt/client.key').read_bytes()
            api_key = (self.stage / 'api/client.key').read_bytes()
            self.assertNotEqual(mqtt_key, api_key)
            self.assertEqual((self.stage / 'api/client.key').stat().st_mode & 0o777, 0o600)
            server.complete = True
            completed = self.replace(server)
        self.assertEqual(completed['state'], 'completed')
        self.assertEqual(completed['device_uid'], DEVICE)
        self.assertEqual(completed['deployment_id'], PREVIOUS)
        self.assertEqual(server.commands, ['prepare-gateway-replacement', 'activate-gateway-replacement',
                                           'prepare-gateway-replacement'])
        self.assertEqual(completed['api_directory'], self.stage / 'api')
        self.assertEqual(completed['node_activations'], [])
        self.assertEqual((self.stage / 'api/client.key').read_bytes(), api_key)
        self.assertEqual((self.stage / 'mqtt/client.key').read_bytes(), mqtt_key)
        self.assertEqual(verify.call_args.args[2].deployment_id, PREVIOUS)

    def test_bad_challenge_cannot_activate_credentials(self):
        server = Server(change_challenge=True)
        with patch.object(replacement, '_profile', side_effect=self.profile):
            with self.assertRaisesRegex(SetupError, 'credentials_invalid'):
                self.replace(server)
        self.assertEqual(server.commands, ['prepare-gateway-replacement'])
        self.assertFalse(server.activated)
        self.assertFalse((self.stage / 'prepared.json').exists())

    def test_only_a_valid_prepared_receipt_can_confirm_expiration(self):
        past = int(time.time()) - 1
        for server, code in ((Server(expires_at=past), 'gateway_replacement_expired'),
                             (Server(expires_at='invalid'), 'gateway_replacement_credentials_invalid'),
                             (Server(expires_at=past, change_challenge=True), 'gateway_replacement_credentials_invalid')):
            with self.subTest(code=code), patch.object(replacement, '_profile', side_effect=self.profile):
                with self.assertRaisesRegex(SetupError, code):
                    self.replace(server)
                self.assertEqual(server.commands, ['prepare-gateway-replacement'])
                self.assertFalse(server.activated)
                self.assertFalse((self.stage / 'prepared.json').exists())

    def test_pin_mode_and_stable_operation_are_checked_before_ssh(self):
        server = Server()
        with self.assertRaisesRegex(SetupError, 'setup_host_unverified'):
            self.replace(server, pin='SHA256:' + 'b' * 43)
        with self.assertRaisesRegex(SetupError, 'request_invalid'):
            self.replace(server, mode='unmanaged')
        self.assertEqual(server.connects, 0)
        with patch.object(replacement, '_profile', side_effect=self.profile):
            self.replace(server)
            with self.assertRaisesRegex(SetupError, 'operation_conflict'):
                self.replace(server, new_uid='02a003000003')
        self.assertEqual(server.connects, 1)

    def test_reinstallation_can_rekey_same_hardware(self):
        server = Server()
        with patch.object(replacement, '_profile', side_effect=self.profile):
            result = self.replace(server, mode='container', new_uid=PREVIOUS)
        self.assertEqual(result['device_uid'], PREVIOUS)
        self.assertTrue(server.activated)

    def test_oidc_handoff_reuses_only_the_registered_client_with_the_same_origin(self):
        server = Server()
        self.stage.mkdir(mode=0o700)
        directory = self.stage / 'api'
        directory.mkdir(mode=0o700)
        scope = replacement._scope(PREVIOUS, PREVIOUS, DEVICE, OPERATION)
        issuer = 'https://server.test/realms/modulinkr'
        handoff = {'issuer': issuer, 'client_id': 'gateway-' + PREVIOUS,
                   'client_secret': 'credential-for-test', 'public_origin': 'https://gateway.test'}
        result = {'identity': handoff, 'server_ca': server.ca}
        with patch.object(replacement, '_remote', return_value=result), patch.object(replacement.httpx, 'Client') as client:
            response = client.return_value.__enter__.return_value.get.return_value
            response.is_success = True
            response.json.return_value = {'issuer': issuer}
            path, settings = replacement._profile(None, 'native', self.stage, scope, 'https://gateway.test',
                                                  'server.test', directory)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(settings.deployment_id, PREVIOUS)
            handoff['public_origin'] = 'https://different-gateway.test'
            with self.assertRaisesRegex(SetupError, 'profile_invalid'):
                replacement._profile(None, 'native', self.stage, scope, 'https://gateway.test', 'server.test', directory)
            client.assert_called_once()


if __name__ == '__main__':
    unittest.main()
