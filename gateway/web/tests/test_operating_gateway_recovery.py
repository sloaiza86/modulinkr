from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from buffer import GatewayBuffer
import operating_gateway_recovery as operating
from setup_state import SetupError


DEPLOYMENT = '010203040506'
UID = 'aabbccddeeff'
SNAPSHOT = '1' * 64
OPERATION = '2' * 32
HOST = 'server.test'
ORIGIN = 'https://gateway.test'


class OperatingGatewayRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        database = self.root / 'buffer.db'
        self.buffer = GatewayBuffer(str(database))
        self.addCleanup(self.buffer.close)
        self.enterContext(patch.object(operating.netstatus, 'DB_PATH', str(database)))
        self.identity_file = self.root / 'identity.json'
        self.enterContext(patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(self.identity_file)}))
        self.enterContext(patch.object(operating.cloud_runtime, 'deployment_id', return_value=DEPLOYMENT))
        self.physical = self.enterContext(patch.object(operating, '_physical_uid', return_value=UID))
        self.radio = self.enterContext(patch.object(operating.recovery, '_observe_gateway', side_effect=AssertionError))
        api_root = self.root / 'api'
        mqtt_root = self.root / 'mqtt' / 'gateway'
        mqtt_root.parent.mkdir(mode=0o700)
        self.enterContext(patch.object(operating.recovery, 'IDENTITY_DIRECTORY', api_root))
        self.enterContext(patch.object(operating.recovery.mqtt_identity, 'MQTT_DIRECTORY', mqtt_root.parent))
        self.api, self.mqtt, self.connection = operating.recovery._destination_paths()
        self._write(self.identity_file, json.dumps(self._identity()).encode())
        self._credentials(api_root, self.api.keys(), 'gateway-api')
        self._credentials(mqtt_root, self.mqtt.keys(), 'gateway-mqtt')
        self._write(self.connection, b'{"host":"old.test","port":8883}')
        stage = self.root / 'staged'
        profile_api, profile_mqtt = stage / 'api', stage / 'mqtt'
        _, self.new_api = self._credentials(profile_api, self.api.keys(), 'gateway-api')
        _, self.new_mqtt = self._credentials(profile_mqtt, self.mqtt.keys(), 'gateway-mqtt')
        staged_identity = stage / 'identity.json'
        self._write(staged_identity, json.dumps(self._identity(secret='synthetic-replacement')).encode())
        staged_connection = stage / 'mqtt.json'
        self.new_connection = b'{"host":"server.test","port":8883}'
        self._write(staged_connection, self.new_connection)
        self.prepare = self.enterContext(patch.object(operating.recovery, '_recover_gateway', return_value={
            'api_directory': profile_api, 'mqtt_directory': profile_mqtt, 'node_activations': [],
            'identity_path': staged_identity, 'connection_path': staged_connection,
        }))
        self.confirm = self.enterContext(patch.object(operating, 'confirm_equipment'))
        self.require_recovery = self.enterContext(patch.object(operating, 'require_equipment_recovery',
                                                               return_value={'equipment_state': 'suspended'}))
        self.backup_access = self.enterContext(patch.object(operating, 'activate_recovered_backup_access'))
        self.remote = SimpleNamespace(fingerprint='SHA256:' + 'b' * 43)
        self.authorize = Mock()

    def _identity(self, *, secret='synthetic-old'):
        return {'issuer': 'https://' + HOST + '/realms/modulinkr', 'client_id': 'gateway-' + DEPLOYMENT,
                'client_secret': secret, 'public_origin': ORIGIN}

    def _write(self, path, value):
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        path.write_bytes(value)
        path.chmod(0o600)

    def _credentials(self, directory, files, role):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, role + '-' + UID)])
        now = datetime.now(timezone.utc)
        certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                       .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                       .not_valid_after(now + timedelta(days=30)).add_extension(x509.BasicConstraints(False, None), True)
                       .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), False)
                       .sign(key, hashes.SHA256()))
        contents = {name: b'test material for ' + name.encode() for name in files}
        contents['client.key'] = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption())
        contents['client.pem'] = certificate.public_bytes(serialization.Encoding.PEM)
        for name, value in contents.items():
            self._write(directory / name, value)
        return directory, certificate.fingerprint(hashes.SHA256()).hex()

    def recover(self, **changes):
        arguments = dict(remote=self.remote, mode='native', server_host=HOST, origin=ORIGIN, deployment=DEPLOYMENT,
                         snapshot_id=SNAPSHOT, operation_id=OPERATION, validate_session=self.authorize)
        return operating.recover_operating_gateway(**{**arguments, **changes})

    def test_restore_keeps_only_the_confirmed_server_of_this_deployment(self):
        old = 'https://previous.example.test'
        self._write(self.identity_file, json.dumps(dict(self._identity(), issuer=old + '/realms/modulinkr')).encode())
        active = dict(deployment_id=DEPLOYMENT, host=HOST, port=8883, origin=old, url=old)
        address = self.api['client.pem'].parent / operating.server_endpoint.FILE
        for changes in (dict(deployment_id='aaaaaaaaaaaa'), dict(host='other.example.test')):
            self._write(address, json.dumps(dict(version=1, active=active | changes)).encode())
            with self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
                self.recover()
        self.prepare.assert_not_called()
        self._write(address, json.dumps(dict(version=1, active=active)).encode())
        result = self.recover()
        self.assertEqual(result.issuer, 'https://' + HOST + '/realms/modulinkr')
        current = operating.CloudSettings('https://' + HOST, str(self.api['client.pem']), '',
                                          trusted_origin='https://' + HOST, deployment_id=DEPLOYMENT)
        self.assertEqual(operating.server_endpoint.selected(current).approved_host, HOST)

    def test_promotes_credentials_once_and_retries_a_lost_confirmation(self):
        self.confirm.side_effect = [SetupError('setup_server_unreachable'), None]
        with self.assertRaisesRegex(SetupError, 'setup_server_unreachable'):
            self.recover()
        self.assertEqual(self.buffer.pending_catalog_recovery(DEPLOYMENT), (OPERATION, self.new_mqtt, HOST, 8883))
        self.assertTrue(self.buffer.consume_catalog_recovery(OPERATION, DEPLOYMENT, self.new_mqtt, HOST, 8883))
        result = self.recover()
        self.assertIsNone(self.buffer.pending_catalog_recovery(DEPLOYMENT))
        self.assertEqual(result.client_id, 'gateway-' + DEPLOYMENT)
        self.assertEqual(result.client_secret, 'synthetic-replacement')
        self.assertEqual(result.ca_certificate, str(self.api['server-ca.pem']))
        self.assertEqual(result, operating.IdentitySettings.load(self.identity_file))
        self.assertEqual(self.connection.read_bytes(), self.new_connection)
        self.assertEqual(self.prepare.call_args.kwargs['previous'], DEPLOYMENT)
        self.assertIs(self.prepare.call_args.kwargs['observe_gateway'], self.physical)
        verification = call(self.remote, 'native', SNAPSHOT, operation_id=OPERATION)
        confirmation = call(self.remote, 'native', SNAPSHOT, DEPLOYMENT, UID, self.new_api, self.new_mqtt,
                            operation_id=OPERATION)
        self.assertEqual(self.require_recovery.call_args_list, [verification, verification])
        self.assertEqual(self.confirm.call_args_list, [confirmation, confirmation])
        self.backup_access.assert_called_once_with(self.remote, HOST)
        self.radio.assert_not_called()

    def test_confirmed_gateway_is_recognized_from_its_promoted_credentials(self):
        self.confirm.side_effect = SetupError('setup_server_unreachable')
        with self.assertRaisesRegex(SetupError, 'setup_server_unreachable'):
            self.recover()
        already_confirmed = {'equipment_state': 'gateway_reenrolled', 'device_uid': UID, 'deployment_id': DEPLOYMENT,
                             'api_fingerprint': self.new_api, 'mqtt_fingerprint': self.new_mqtt}
        self.require_recovery.return_value = already_confirmed
        local_identity = self.identity_file.read_bytes()
        result = self.recover(completed_only=True)
        self.assertEqual(result, operating.IdentitySettings.load(self.identity_file))
        self.assertEqual(self.identity_file.read_bytes(), local_identity)
        self.prepare.assert_called_once()
        self.confirm.assert_called_once()
        self.backup_access.assert_called_once_with(self.remote, HOST)

        for field in ('device_uid', 'deployment_id', 'api_fingerprint', 'mqtt_fingerprint'):
            with self.subTest(field=field), self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
                self.require_recovery.return_value = {**already_confirmed, field: 'a' * len(already_confirmed[field])}
                self.recover(completed_only=True)
        self.require_recovery.return_value = already_confirmed
        self._write(self.connection, b'{"changed":true}')
        with self.assertRaisesRegex(SetupError, 'backup_gateway_destination_conflict'):
            self.recover(completed_only=True)
        self.confirm.assert_called_once()
        self.backup_access.assert_called_once()

    def test_confirmation_only_does_not_prepare_a_suspended_gateway(self):
        with self.assertRaisesRegex(SetupError, 'server_backup_trust_recovery_required'):
            self.recover(completed_only=True)
        self.prepare.assert_not_called()
        self.confirm.assert_not_called()

    def test_foreign_keycloak_profile_is_rejected_before_contacting_server(self):
        self._write(self.identity_file, json.dumps({**self._identity(), 'client_id': 'gateway-other'}).encode())
        with self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
            self.recover()
        self.prepare.assert_not_called()
        self.confirm.assert_not_called()

    def test_different_restore_cannot_resume_a_previously_staged_operation(self):
        self.prepare.side_effect = SetupError('setup_server_unreachable')
        with self.assertRaisesRegex(SetupError, 'setup_server_unreachable'):
            self.recover()
        self.prepare.reset_mock()
        with self.assertRaisesRegex(SetupError, 'backup_gateway_destination_conflict'):
            self.recover(snapshot_id='3' * 64)
        self.prepare.assert_not_called()
        self.confirm.assert_not_called()

    def test_credential_changed_during_reservation_is_not_overwritten(self):
        def alter_certificate(*_, **__):
            self._write(self.api['client.pem'], b'changed during recovery')
            return self.prepare.return_value

        self.prepare.side_effect = alter_certificate
        with self.assertRaisesRegex(SetupError, 'backup_gateway_destination_conflict'):
            self.recover()
        self.assertEqual(self.api['client.pem'].read_bytes(), b'changed during recovery')
        self.confirm.assert_not_called()

    def test_gateway_changed_during_reservation_is_not_activated_locally(self):
        self.physical.side_effect = [UID, '102030405060']
        before = self.api['client.pem'].read_bytes()
        with self.assertRaisesRegex(SetupError, 'backup_gateway_identity_invalid'):
            self.recover()
        self.assertEqual(self.api['client.pem'].read_bytes(), before)
        self.confirm.assert_not_called()
