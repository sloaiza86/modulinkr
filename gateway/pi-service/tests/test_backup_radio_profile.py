"""Comprueba el perfil LoRa portable y la protección de la sesión de radio."""

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import backup_radio_profile as radio
from gateway_service import GatewayService


OLDER = '02a003000001'
DEVICE = '02a003000002'
KEY = 'a' * 32


class RadioProfileBackupTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.database = self.root / 'product.db'
        self.stage = self.root / 'snapshot'
        (self.stage / 'gateway').mkdir(mode=0o700, parents=True)
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript('CREATE TABLE net_migration(state TEXT);'
                                     'CREATE TABLE gateway_status(id INT,t_updated REAL,lora_link INT);')
        self.profile = radio.validate_profile({**radio.DEFAULTS, 'network_id': 42, 'security_enabled': True}, KEY)
        self.default = radio.validate_profile(radio.DEFAULTS)

    def test_channel_including_both_edges_must_fit_the_declared_region(self):
        for region, (band, low, high) in radio.REGION_BANDS.items():
            for width in (125, 250, 500):
                first = low * 1_000_000 + width * 500
                last = high * 1_000_000 - width * 500
                for frequency in (first, last):
                    self.assertEqual(radio.radio_band(region, frequency, width), band)
                for frequency in (first - 1, last + 1):
                    with self.assertRaises(radio.RadioBackupError):
                        radio.radio_band(region, frequency, width)

    def test_setup_checks_the_declared_hardware_against_the_staged_profile(self):
        marker = self.root / 'radio-hardware.json'
        radio._write_json(marker, {'band': 'HF'})
        with self.assertRaises(radio.RadioBackupError):
            radio.check_setup_hardware(self.stage, self.root)
        radio._write_json(self.stage / radio.RADIO_PROFILE_MEMBER, self.profile.values)
        radio.check_setup_hardware(self.stage, self.root)
        radio._write_json(marker, {'band': 'LF'})
        with self.assertRaisesRegex(radio.RadioBackupError, 'setup_radio_band_mismatch'):
            radio.check_setup_hardware(self.stage, self.root)

    def test_radio_profile_commitment_canonically_binds_the_key_and_network_settings(self):
        canonical = json.dumps({'profile': self.profile.values, 'key': KEY}, sort_keys=True,
                               separators=(',', ':')).encode('ascii')
        expected = sha256(b'ModuLinkr gateway recovery radio profile v1\0' + canonical).hexdigest()
        self.assertEqual(radio.radio_profile_commitment(self.profile), expected)
        values = dict(reversed(list(self.profile.values.items())))
        self.assertEqual(radio.radio_profile_commitment(radio.LoRaProfile(values, KEY.upper())), expected)
        self.assertNotEqual(radio.radio_profile_commitment(radio.LoRaProfile({**values, 'network_id': 43}, KEY)), expected)
        self.assertNotEqual(radio.radio_profile_commitment(radio.LoRaProfile(values, 'b' * 32)), expected)
        for invalid in (None, self.default, radio.LoRaProfile(values), radio.LoRaProfile(values, '0' * 32)):
            with self.assertRaises(radio.RadioBackupError):
                radio.radio_profile_commitment(invalid)

    def test_capture_saves_only_lora_and_separates_the_key(self):
        entries = {variable: str(int(self.profile.values[field]) if field == 'security_enabled'
                                 else self.profile.values[field]) for field, variable in radio.ENV_FIELDS.items()}
        entries.update({radio.KEY_FIELD: KEY, 'MODULINKR_MQTT_PASS': 'fixture-only',
                        'MODULINKR_API_KEY_FILE': '/another/file'})
        native = ''.join(f'{name}={value}\n' for name, value in entries.items())
        with patch.object(radio, '_sudo', return_value=native), patch.object(radio, 'is_compose', return_value=False):
            members = radio.capture_radio_profile(self.stage, self.database)
        public = members[radio.RADIO_PROFILE_MEMBER]
        material = members[radio.RADIO_KEY_MEMBER]
        self.assertEqual(json.loads(public.read_bytes()), self.profile.values)
        self.assertNotIn(KEY.encode(), public.read_bytes())
        self.assertNotIn(b'fixture-only', public.read_bytes())
        self.assertEqual(material.read_bytes(), KEY.encode())
        self.assertEqual(material.stat().st_mode & 0o777, 0o600)
        self.assertEqual(radio.load_radio_profile(self.stage), self.profile)

    def test_missing_embedded_key_uses_separately_protected_material(self):
        with patch.object(radio, '_current_profile', return_value=self.profile):
            members = radio.capture_radio_profile(self.stage, self.database, include_key=False)
        self.assertNotIn(radio.RADIO_KEY_MEMBER, members)
        key_file = self.root / 'protected.key'
        with patch.dict(os.environ, {'MODULINKR_LORA_RECOVERY_KEY_FILE': str(key_file)}):
            with self.assertRaisesRegex(radio.RadioBackupError, 'radio_key_required'):
                radio.load_radio_profile(self.stage)
            key_file.write_text(KEY + '\n')
            key_file.chmod(0o600)
            self.assertEqual(radio.load_radio_profile(self.stage), self.profile)
        self.assertEqual(radio.load_radio_profile(self.stage, recovery_key=KEY), self.profile)

    def test_active_migration_blocks_capture_and_application(self):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute("INSERT INTO net_migration VALUES ('saltada')")
        with patch.object(radio, '_sudo') as sudo, patch.object(radio, 'is_compose', return_value=False):
            with self.assertRaisesRegex(radio.RadioBackupError, 'migration_active'):
                radio.capture_radio_profile(self.stage, self.database)
            with self.assertRaisesRegex(radio.RadioBackupError, 'migration_active'):
                radio.restore_radio_profile(self.profile, database=self.database,
                                            previous_uid=OLDER, device_uid=DEVICE)
        sudo.assert_not_called()

    def test_encrypted_same_uid_does_not_reset_transmission_session(self):
        with patch.object(radio, '_current_profile', return_value=self.default), \
                patch.object(radio, 'is_compose', return_value=False), patch.object(radio, '_sudo') as sudo:
            with self.assertRaisesRegex(radio.RadioBackupError, 'nonce_continuity_required'):
                radio.restore_radio_profile(self.profile, database=self.database,
                                            previous_uid=OLDER, device_uid=OLDER)
        sudo.assert_not_called()
        with patch.object(radio, '_current_profile', return_value=self.profile), \
                patch.object(radio, 'is_compose', return_value=False), patch.object(radio, '_sudo') as sudo:
            radio.restore_radio_profile(self.profile, database=self.database,
                                        previous_uid=OLDER, device_uid=OLDER)
        sudo.assert_not_called()

    def test_native_sends_key_through_stdin_and_waits_for_fresh_radio(self):
        def applied(_script, *, data, timeout):
            self.assertIn(f'MODULINKR_SEC_KEY={KEY}\n', data)
            self.assertNotIn('MQTT', data)
            with closing(sqlite3.connect(self.database)) as connection, connection:
                connection.execute('INSERT INTO gateway_status VALUES (1, ?, 1)', (time.time(),))

        with patch.object(radio, '_native_profile', side_effect=[self.default, self.profile]), \
                patch.object(radio, 'is_compose', return_value=False), patch.object(radio, '_sudo', side_effect=applied) as sudo:
            radio.restore_radio_profile(self.profile, database=self.database,
                                        previous_uid=OLDER, device_uid=DEVICE)
        self.assertEqual(sudo.call_args.args, (radio.SET_NET,))

    def test_compose_keeps_destination_identity_and_waits_for_requested_revision(self):
        radio.report_profile(self.database, self.default, DEVICE, '1' * 32, True)

        def acknowledge(_interval):
            entry, requested = radio.requested_profile(self.database)
            self.assertEqual(entry['device_uid'], DEVICE)
            self.assertEqual(requested, self.profile)
            radio.report_profile(self.database, requested, DEVICE, entry['generation'], True)

        with patch.object(radio, 'is_compose', return_value=True), patch.object(radio.time, 'sleep', side_effect=acknowledge):
            radio.restore_radio_profile(self.profile, database=self.database,
                                        previous_uid=OLDER, device_uid=DEVICE)
        request, _ = radio.requested_profile(self.database)
        effective, _ = radio._runtime_entry(self.database, True)
        self.assertEqual(request['device_uid'], DEVICE)
        self.assertEqual(effective['generation'], request['generation'])
        self.assertFalse((self.root / '.modulinkr-radio-sessions.sqlite').exists())

    def test_radio_backup_cannot_be_completed_when_profile_changes_between_captures(self):
        with patch.object(radio, '_current_profile', return_value=self.profile):
            with self.assertRaisesRegex(radio.RadioBackupError, 'profile_changed'):
                radio.capture_radio_profile(self.stage, self.database, previous=self.default)

    def test_compose_does_not_accept_acknowledgement_from_other_hardware(self):
        radio.report_profile(self.database, self.profile, OLDER, '1' * 32, True)
        with patch.object(radio, 'is_compose', return_value=True):
            with self.assertRaisesRegex(radio.RadioBackupError, 'configuration_unavailable'):
                radio.restore_radio_profile(self.profile, database=self.database, previous_uid=OLDER,
                                            device_uid=DEVICE)
        self.assertIsNone(radio.requested_profile(self.database))

    def test_compose_worker_reports_ready_only_after_the_live_radio_is_confirmed(self):
        generation = '2' * 32
        radio._write_json(radio._runtime_path(self.database), {'profile': self.profile.values, 'key': KEY,
                                                              'device_uid': DEVICE, 'generation': generation})
        with patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'container', 'MODULINKR_DB': str(self.database),
                                     'MODULINKR_SEC_ENABLED': '0'}):
            service = GatewayService()
        service.identity = SimpleNamespace(uid=DEVICE)
        with closing(sqlite3.connect(self.database)) as connection:
            service.buf = SimpleNamespace(conn=connection)
            with patch.object(service, 'radio_link_ready', side_effect=[False, True]):
                service._portable_radio_tick(1)
                first, profile = radio._runtime_entry(self.database, True)
                self.assertEqual(first['generation'], generation)
                self.assertFalse(first['ready'])
                self.assertEqual(profile, self.profile)
                service._portable_radio_tick(2)
        effective, _ = radio._runtime_entry(self.database, True)
        self.assertTrue(effective['ready'])

    def test_compose_reserves_the_live_session_before_using_the_same_gateway_key(self):
        generation = '3' * 32
        radio._write_json(radio._runtime_path(self.database), {'profile': self.profile.values, 'key': KEY,
            'device_uid': DEVICE, 'generation': generation, 'radio_sessions_reserved': True})
        with patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'container', 'MODULINKR_DB': str(self.database),
                                     'MODULINKR_SEC_ENABLED': '0'}):
            service = GatewayService()
        attempts = iter((False, True))
        service.identity = SimpleNamespace(uid=DEVICE, refresh_reservation=lambda: next(attempts))
        with closing(sqlite3.connect(self.database)) as connection, patch.object(service, 'radio_link_ready', return_value=True):
            service.buf = SimpleNamespace(conn=connection)
            service._portable_radio_tick(1)
            self.assertIsNone(service.sec_key)
            with self.assertRaises(FileNotFoundError):
                radio._runtime_entry(self.database, True)
            service._portable_radio_tick(2)
        effective, profile = radio._runtime_entry(self.database, True)
        self.assertEqual(effective['generation'], generation)
        self.assertTrue(effective['ready'])
        self.assertEqual(profile, self.profile)


if __name__ == '__main__':
    unittest.main()
