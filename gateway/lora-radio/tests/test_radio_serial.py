"""Verifica la interfaz serie del firmware con un SX1262 simulado."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class RadioSerialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which('clang++') or shutil.which('g++')
        if not compiler:
            raise unittest.SkipTest('No hay compilador C++ de anfitrión')
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        for header in ['Arduino.h', 'esp_timer.h', 'esp_ota_ops.h', 'RadioLib.h', 'SSD1306Wire.h', 'nvs.h']:
            (directory / header).touch()
        fixture = Path(__file__).with_name('radio_serial_fixture.cpp')
        cls.binary = directory / 'radio-serial'
        subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
                        '-I', str(directory), str(fixture), '-o', str(cls.binary)], check=True)

    def test_serial_validation_and_limits(self):
        subprocess.run([self.binary, 'commands'], check=True)

    def test_collects_pending_reception_before_transmit(self):
        subprocess.run([self.binary, 'irq'], check=True)

    def test_next_irq_survives_usb_dump_of_previous_packet(self):
        subprocess.run([self.binary, 'irq-during-usb'], check=True)

    def test_rearms_reception_without_retransmitting(self):
        subprocess.run([self.binary, 'recovery'], check=True)

    def test_partial_profile_rollback_and_recovery(self):
        subprocess.run([self.binary, 'profiles'], check=True)

    def test_identity_available_after_radio_initialization_error(self):
        subprocess.run([self.binary, 'initialization'], check=True)

    def test_startup_delay_is_validated_persisted_and_precedes_output(self):
        subprocess.run([self.binary, 'startup-delay'], check=True)

    def test_oled_approved_frames(self):
        # Huellas de la columna «Propuesta» de la lámina T1 a escala 1.
        # Se lee cada fila de izquierda a derecha, con un byte 0 o 1 por píxel.
        expected = {
            'startup': '417fad4d0115f645c8461e150fe3e8da1b78a19d04d421d603e5abf503fcbab9',
            'setup': '8af4a7d9cad980db21bda0a996caa5c4f0ddec8a24b05318a2f4ce841afa9e75',
            'installing': 'ae6d05ec0a6b2b5dc379aee5103b46417dc24fa3d585587466a5ec7fc4d14e0d',
            'operating': '2e65268cd9fe303b2fa0d9a960caa3cebf1785357bd9465ac211315b10a25c02',
            'offline_nodes': '223a265e31fad0823525f7d464a577f5c5ff17f7f615f0842a8bc50ef82c6bec',
            'missing_count': 'b2ff2c2cf26baefca9994e544fec138cca1e60938476147c8ed5416b756d03e9',
            'full_network': '91a74b51876cb544708d69d28b47c7a5923c3e903bd168327022f75da63d9ee3',
            'no_network': '47d16348fcd1d158e884db62bf20675c2baf9568590adcec2ff14eb33fd8921f',
            'disconnected': '7ed4bec6b31878a301bfe2b5e08988c2db83be3c47ff43fbb5227ebaf5c7454d',
            'radio_unavailable': 'd4e30a80dd8632b797b63aa50db6ed2a8b963d7e6645fcf0292fe50a7baa31c9',
            'hotspot': 'e45d4ea168091f3a093aa42c877e7956012d7c850f1a6432cf6fa1bf8e5054ae',
            'wifi_connecting': 'a4ec44f30abe7d833e7a706b5b84a4585206ac134acaa1c790971053a12dc230',
            'restarting': 'c9dfef9c25da7279437b2eb3da20e48e28b1ead6b7df63fcb1c82ea994de4b74',
        }
        languages = {'es', 'en', 'ca', 'ca-valencia', 'eu', 'gl', 'oc-aranes'}
        output = subprocess.check_output([self.binary, 'oled-frames'], text=True)
        seen = set()
        for line in output.splitlines():
            language, state, pixels = line.split()
            with self.subTest(language=language, state=state):
                self.assertNotIn((language, state), seen)
                seen.add((language, state))
                self.assertEqual(len(pixels), 128 * 64)
                self.assertEqual(set(pixels), {'0', '1'})
                if language == 'es':
                    self.assertEqual(sha256(bytes(map(int, pixels))).hexdigest(), expected[state])
        self.assertEqual(seen, {(lang, state) for lang in languages for state in expected})

    def test_oled_startup_operating_redraw_and_status_deadline(self):
        subprocess.run([self.binary, 'oled-startup-operating'], check=True)

    def test_oled_hotspot_has_complete_key_and_prg_works_without_logging_key(self):
        subprocess.run([self.binary, 'oled-hotspot'], check=True)

    def test_oled_wifi_connecting_clears_key_and_expires_without_status(self):
        subprocess.run([self.binary, 'oled-wifi-connecting'], check=True)

    def test_oled_restart_ack_and_deadline_across_millis_wrap(self):
        subprocess.run([self.binary, 'oled-restart'], check=True)

    def test_oled_reports_definitive_radio_initialization_failure(self):
        subprocess.run([self.binary, 'oled-radio-init-failure'], check=True)

    def test_oled_waits_for_radio_retries_and_recovers_previous_status(self):
        subprocess.run([self.binary, 'oled-radio-recovery'], check=True)

    def test_oled_all_screens_in_seven_languages(self):
        subprocess.run([self.binary, 'oled-catalogs'], check=True)

    def test_oled_locale_persists_and_never_refreshes_status(self):
        subprocess.run([self.binary, 'oled-locale-persistence'], check=True)

    def test_gateway_installation_language_reaches_radio_and_survives_restart(self):
        import asyncio
        import json
        import os
        import sys
        from unittest.mock import AsyncMock, Mock, patch

        gateway = Path(__file__).resolve().parents[2]
        self.addCleanup(sys.path.__setitem__, slice(None), sys.path.copy())
        sys.path[:0] = [str(gateway / 'pi-service'), str(gateway / 'pi-web')]
        import gateway_service
        import settingsapi

        settings = self.binary.parent / 'preferences.json'
        updates = []
        with patch.object(settingsapi, 'SETTINGS_PATH', str(settings)), \
                patch.dict(os.environ, MODULINKR_WEB_SETTINGS=str(settings)), \
                patch.object(gateway_service.wifi_recovery_client, 'request', return_value=None), \
                patch.object(gateway_service.maintenance, 'display_request', return_value=None):
            service = gateway_service.GatewayService()
            service.ser = Mock()
            service.ser.write.side_effect = len
            service._oled_access = lambda: service._oled_operating('https://192.0.2.10:9445')
            service._node_counts = lambda: (3, 5)
            service._record_wifi_display = Mock()
            settingsapi.save_installation_locale('en')
            for index, tag in enumerate(['en', *sorted(gateway_service.protocol.OLED_LOCALES)]):
                if index:
                    request = Mock(body=AsyncMock(return_value=json.dumps({'locale': tag}).encode()))
                    result = asyncio.run(settingsapi.post_ajustes(request))
                    self.assertTrue(result['ok'])
                self.assertEqual(settingsapi.get_ajustes()['locale'], tag)
                service.push_oled()
                lines = service.ser.write.call_args.args[0]
                self.assertEqual(lines.splitlines()[0], f'OLED_LOCALE {tag}'.encode())
                updates.append(tag.encode() + b'\n' + lines)
        subprocess.run([self.binary, 'gateway-locale'], input=b''.join(updates), check=True)
