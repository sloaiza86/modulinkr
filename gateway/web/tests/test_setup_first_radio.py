"""Ensaya el primer acceso con un USB simulado, sin radio ni cuentas reales."""

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
import io
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import radio_firmware
import setup_api
import setup_first_radio as first
import setup_radio
import setup_state


ORIGIN = 'https://192.0.2.10'
PATH = '/api/setup/first-radio'
PORT = '/dev/ttyUSB0'
CONFIRM = dict(action='confirm', model='Heltec WiFi LoRa 32 V3', replace=True)


class FirstRadioTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            'MODULINKR_SETUP_DIRECTORY': str(self.root),
            'MODULINKR_SETUP_ORIGIN': ORIGIN,
            'MODULINKR_SETUP_PLATFORM': 'native',
            'MODULINKR_SETUP_AUTO_PORT': '1',
            'MODULINKR_NATIVE_PC': '0',
            'MODULINKR_IDENTITY_CONFIG': str(self.root / 'identity.json'),
            'MODULINKR_PORT': PORT,
        }))
        self.enterContext(patch('setup_state.time.time', lambda: self.now))
        self.enterContext(patch('setup_api.settingsapi.save_installation_locale'))
        self.enterContext(patch.object(setup_state, 'physical_addresses', return_value=['192.0.2.10']))
        self.enterContext(patch.object(first, 'USB_ROOT', self.root))
        self.state = setup_state.SetupState(self.root)
        self.code = self.state.issue()
        app = FastAPI()
        app.include_router(setup_api.router_for(lambda: False))
        self.client = TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN})
        self.addCleanup(self.client.close)
        self.release = Mock()
        self.device = dict(socket='1-4', adapter='adapter-a', number=1, device=[PORT, 1, 21, 100])
        self.connected = dict(self.device)
        self.enterContext(patch.object(first, '_device', side_effect=lambda port: self.connected))
        self.read_image = first._image
        self.read_serial = radio_firmware.read_version
        self.image = self.enterContext(patch.object(first, '_image', return_value=(
            [(0, b'boot'), (0xe000, b'app')], '0.5.8', 'included')))
        self.link = Mock()
        self.link.write.side_effect = len
        self.version = None
        self.enterContext(patch.object(radio_firmware, 'read_version', side_effect=self.read_version))
        self.chip = Mock(CHIP_NAME='ESP32-S3', secure_download_mode=False)
        self.chip.read_mac.return_value = (2, 1, 2, 3, 4, 5)
        self.tool = Mock()
        self.tool.detect_chip.return_value = closing(self.chip)
        self.tool.write_flash.side_effect = self.flash
        self.worker = self.enterContext(patch.object(first.subprocess, 'run', side_effect=self.worker_run))

    def flash(self, *_args, **_kwargs):
        self.version = '0.5.8'

    def read_version(self, port, _timeout, *, on_version=None):
        self.assertEqual(port, PORT)
        if not self.version:
            raise radio_firmware.RadioUpdateError('radio_boot_unconfirmed')
        if on_version:
            on_version(self.link, self.version)
        return self.version

    def worker_run(self, command, **options):
        self.assertEqual(command[:2], ['/usr/bin/timeout', '--kill-after=3s'])
        self.assertEqual(command[-3:], [sys.executable, '-B', first.__file__])
        self.assertEqual(options['stdout'], subprocess.DEVNULL)
        self.assertEqual(options['stderr'], subprocess.DEVNULL)
        self.assertRegex(options['input'], rb'^[0-9a-f]{32}$')
        modules = {'esptool': SimpleNamespace(cmds=self.tool), 'esptool.cmds': self.tool}
        with patch.dict(sys.modules, modules), patch.object(sys, 'stdin', io.StringIO(options['input'].decode())):
            return SimpleNamespace(returncode=first._worker())

    def request(self, body=None, status=200, **kwargs):
        result = (self.client.get(PATH, **kwargs) if body is None else self.client.post(PATH, json=body, **kwargs))
        self.assertEqual(result.status_code, status, result.text)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertNotIn(self.code, result.text)
        self.assertNotIn(PORT, result.text)
        self.assertFalse(set(result.json()) - {'phase', 'error', 'detail'})
        return result.json()

    def status(self):
        return self.request()['phase']

    def process(self):
        setup_radio.process(self.state, PORT, self.release)

    def start(self):
        self.assertEqual(self.request({'action': 'check'})['phase'], 'checking')
        self.process()

    def confirm(self):
        self.start()
        self.assertEqual(self.status(), 'confirm')
        self.assertEqual(self.request(CONFIRM)['phase'], 'checking')
        self.process()
        self.assertEqual(self.status(), 'disconnect')

    def unplug(self):
        self.connected = None
        self.process()
        self.assertEqual(self.status(), 'reconnect')

    def reconnect(self, **fields):
        self.connected = self.device | dict(number=2, device=[PORT, 1, 22, 200]) | fields
        self.process()

    def test_worker_timeout_and_interrupted_code_output_keep_hdmi_available(self):
        self.worker.side_effect = subprocess.TimeoutExpired('programmer', 30)
        self.start()
        self.assertEqual(self.request()['error'], 'timeout')
        self.version = '0.5.7'
        self.link.write.side_effect = OSError('disconnected')
        self.start()
        self.assertEqual(self.request()['error'], 'boot')
        self.worker.assert_called_once()
        self.tool.write_flash.assert_not_called()
        self.state.redeem(self.code, 'es')

    def test_checks_stop_on_renewal_or_after_attempts_are_exhausted(self):
        self.confirm()
        self.unplug()
        self.now += 1
        fresh = self.state.issue(renew=True)
        self.reconnect()
        self.assertEqual(self.request()['error'], 'timeout')
        self.confirm()
        self.unplug()
        other = '01234567' if fresh != '01234567' else '11234567'
        for _ in range(setup_state.ATTEMPT_LIMIT):
            with self.assertRaises(setup_state.SetupError):
                self.state.redeem(other, 'es')
        self.reconnect(number=3, device=[PORT, 1, 23, 300])
        self.request(status=404)
        self.tool.write_flash.assert_not_called()
        self.link.write.assert_not_called()

    def test_secure_chip_or_change_after_stub_is_refused(self):
        self.chip.secure_download_mode = True
        self.start()
        self.assertEqual(self.request()['error'], 'identity')
        self.chip.secure_download_mode = False
        self.confirm()
        self.unplug()
        self.tool.attach_flash.side_effect = lambda _: self.connected.update(adapter='another')
        self.reconnect()
        self.assertEqual(self.request()['error'], 'changed')
        self.tool.write_flash.assert_not_called()

    def test_expired_confirmation_and_missing_image_do_not_start_a_write(self):
        self.start()
        self.now += first.LIMITS['confirm']
        self.assertEqual(self.request(CONFIRM), dict(phase='failed', error='timeout'))
        self.image.side_effect = FileNotFoundError()
        self.start()
        self.assertEqual(self.request()['error'], 'failed')
        self.tool.write_flash.assert_not_called()

    def test_only_the_bundled_image_is_used_and_nvs_is_skipped(self):
        path = self.root / 'lora-radio.bin'
        data = bytearray(0x10200)
        data[0] = data[0x10000] = 0xE9
        struct.pack_into('<HBBII', data, 0x8000, 0x50AA, 1, 2, 0x9000, 0x5000)
        struct.pack_into('<I', data, 0x10020, 0xABCD5432)
        data[0x100b0:0x100b6] = bytes.fromhex('010203040506')
        data[0x10100:0x1010b] = b'MLFW:0.5.8\x00'
        path.write_bytes(data)
        self.image.side_effect = self.read_image
        self.tool.write_flash.side_effect = lambda *a, **k: setattr(self, 'version', '0.5.8+010203040506')
        with patch.object(setup_radio, 'IMAGE', path):
            self.confirm()
            self.unplug()
            self.reconnect()
        self.assertEqual(self.status(), 'ready')
        self.assertEqual(self.tool.write_flash.call_args.args[1], [(0, data[:0x9000]), (0xe000, data[0xe000:])])
        self.assertIn(self.code, self.link.write.call_args.args[0].decode())

    def test_code_uses_the_open_connection_that_reported_the_version(self):
        self.link.readline.return_value = b'[fw] version=0.5.7+010203040506\n'
        with patch.object(radio_firmware.serial, 'Serial', return_value=closing(self.link)), \
                patch.object(radio_firmware, 'read_version', self.read_serial):
            self.start()
        self.assertEqual(self.status(), 'ready')
        self.assertEqual(self.link.write.call_args_list[0].args, (b'FW?\n',))
        self.assertEqual(len(self.link.write.call_args_list), 2)
        self.assertIn('OLED_SETUP ' + ORIGIN + ' ' + self.code, self.link.write.call_args.args[0].decode())
        self.tool.detect_chip.assert_not_called()

    def test_running_firmware_is_preserved_including_older_versions(self):
        self.version = '0.1.1'
        self.assertTrue(self.client.get('/api/setup').json()['firstRadio'])
        with self.assertRaises(setup_state.SetupError):
            self.state.redeem('01234567' if self.code != '01234567' else '11234567', 'es')
        self.start()
        self.assertEqual(self.status(), 'ready')
        self.assertIn(self.code, self.link.write.call_args.args[0].decode())
        self.tool.detect_chip.assert_not_called()
        self.tool.write_flash.assert_not_called()
        with closing(self.state._connect()) as db:
            self.assertEqual(self.state._state(db)['attempts'], 1)
        self.request(CONFIRM, 409)

    def test_same_adapter_socket_and_chip_required_before_writing_once(self):
        self.confirm()
        self.process()
        self.request(CONFIRM, 409)
        self.tool.write_flash.assert_not_called()
        self.unplug()
        self.process()
        self.tool.write_flash.assert_not_called()
        self.reconnect()
        self.assertEqual(self.status(), 'ready')
        self.process()
        self.tool.write_flash.assert_called_once_with(self.tool.run_stub.return_value,
                                                     self.image.return_value[0], flash_size='keep')
        self.assertEqual(self.tool.detect_chip.call_count, 2)
        self.assertIn('OLED_SETUP ' + ORIGIN + ' ' + self.code, self.link.write.call_args.args[0].decode())
        self.assertEqual(self.state.display()[0], self.code)

    def test_remote_request_cannot_supply_a_port_a_file_or_usb_events(self):
        for body in [dict(action='write'), dict(action='reconnect'), dict(action='disconnect'),
                     dict(action='check', port=PORT), dict(action='check', data='payload'),
                     dict(CONFIRM, image='image'), dict(CONFIRM, replace=1),
                     dict(CONFIRM, model='ESP32-S3'), dict(action='confirm')]:
            self.request(body, 400)
        self.request(CONFIRM, 409)
        self.request(dict(action='check'), 403, headers={'Origin': 'https://other.invalid'})
        self.request(dict(action='check'), 403, headers={'Sec-Fetch-Site': 'cross-site'})
        self.request(dict(action='check'), 403, params={'file': 'image'})
        self.start()
        self.client.cookies.clear()
        self.assertEqual(self.status(), 'idle')
        self.request(CONFIRM, 409)
        self.request(dict(action='check'), 409)
        self.connected = None
        self.process()
        self.reconnect()
        self.tool.write_flash.assert_not_called()

    def test_cancellation_and_timeout_prevent_replay(self):
        self.confirm()
        self.unplug()
        self.request(dict(action='cancel'))
        self.reconnect()
        self.assertEqual(self.status(), 'idle')
        self.confirm()
        self.now += first.RECONNECT_SECONDS - 1
        self.unplug()
        self.now += 2
        self.reconnect()
        self.assertEqual(self.request()['error'], 'timeout')
        self.tool.write_flash.assert_not_called()
        self.state.redeem(self.code, 'es')

    def test_usb_gone_before_confirmation_and_renumbering_without_detach_do_not_count(self):
        self.start()
        self.connected = None
        self.request(CONFIRM)
        self.process()
        self.assertEqual(self.request()['error'], 'changed')
        self.connected = self.device
        self.confirm()
        self.reconnect()
        self.assertEqual(self.request()['error'], 'changed')
        self.tool.write_flash.assert_not_called()

    def test_serial_disappearing_without_usb_removal_does_not_authorize(self):
        self.confirm()
        (self.root / self.device['socket']).mkdir()
        self.connected = None
        self.process()
        self.assertEqual(self.status(), 'disconnect')
        self.reconnect()
        self.assertEqual(self.request()['error'], 'changed')
        self.tool.write_flash.assert_not_called()

    def test_changed_chip_behind_same_adapter_is_refused(self):
        self.confirm()
        self.unplug()
        self.chip.read_mac.return_value = (2, 1, 2, 3, 4, 6)
        self.reconnect()
        self.assertEqual(self.request()['error'], 'changed')
        self.tool.write_flash.assert_not_called()

    def test_changed_usb_or_unidentified_chip_never_writes(self):
        for change in (dict(socket='1-5'), dict(adapter='adapter-b'), dict(number=1), dict(device=self.device['device'])):
            self.connected = self.device
            self.confirm()
            self.unplug()
            self.reconnect(**change)
            self.assertEqual(self.request()['error'], 'changed')
        self.chip.CHIP_NAME = 'ESP32'
        self.start()
        self.assertEqual(self.request()['error'], 'identity')
        self.chip.CHIP_NAME = 'ESP32-S3'
        self.chip.read_mac.return_value = (0,) * 6
        self.start()
        self.assertEqual(self.request()['error'], 'identity')
        self.tool.write_flash.assert_not_called()

    def test_changed_image_and_responding_radio_after_reconnect_are_preserved(self):
        self.confirm()
        self.unplug()
        self.image.return_value = ([(0, b'other')], '0.5.9', 'other')
        self.reconnect()
        self.assertEqual(self.status(), 'failed')
        self.confirm()
        self.unplug()
        self.version = '0.4.0'
        self.reconnect(number=3, device=[PORT, 1, 25, 300])
        self.assertEqual(self.status(), 'failed')
        self.tool.write_flash.assert_not_called()

    def test_lost_power_or_unconfirmed_boot_never_repeats_a_write(self):
        self.confirm()
        self.unplug()
        self.tool.write_flash.side_effect = OSError()
        self.reconnect()
        self.process()
        self.assertEqual(self.status(), 'failed')
        self.tool.write_flash.assert_called_once()
        self.assertEqual(self.state.display()[0], self.code)
        self.confirm()
        self.unplug()
        self.tool.write_flash.side_effect = None
        self.reconnect(number=3, device=[PORT, 1, 25, 300])
        self.assertEqual(self.request()['error'], 'boot')
        self.assertEqual(self.tool.write_flash.call_count, 2)
        self.link.write.assert_not_called()
        self.state.redeem(self.code, 'es')

    def test_expired_code_is_renewed_but_the_attempt_limit_is_preserved(self):
        self.now += setup_state.CODE_LIFETIME + 1
        self.version = '0.5.7'
        self.start()
        fresh = self.state.display()[0]
        self.assertIn(fresh, self.link.write.call_args.args[0].decode())
        self.assertEqual(self.state.display()[1], setup_state.CODE_LIFETIME)
        other = '01234567' if fresh != '01234567' else '11234567'
        for _ in range(setup_state.ATTEMPT_LIMIT):
            with self.assertRaises(setup_state.SetupError):
                self.state.redeem(other, 'es')
        self.request(dict(action='check'), 404)
        self.assertIsNone(self.state.display())

    def test_redeeming_during_confirmation_or_before_write_keeps_the_session(self):
        self.confirm()
        self.unplug()
        sessions = []
        self.tool.attach_flash.side_effect = lambda _: sessions.append(self.state.redeem(self.code, 'es'))
        self.reconnect()
        self.tool.write_flash.assert_not_called()
        self.assertEqual(self.state.session(sessions[0]), 'es')
        self.assertNotIn('firstRadio', self.client.get('/api/setup').json())
        self.request(dict(action='check'), 404)
        self.now += setup_state.SESSION_LIFETIME + 1
        self.state.issue()
        self.request(dict(action='check'), 404)

    def test_restarted_service_does_not_resume_a_physical_challenge(self):
        self.confirm()
        self.unplug()
        with patch.object(first, 'PROCESS', 'another-process'):
            self.reconnect()
        self.assertEqual(self.request()['error'], 'interrupted')
        self.tool.write_flash.assert_not_called()

    def test_compose_linux_missing_setup_and_pending_identity_are_closed(self):
        for variables in [dict(MODULINKR_SETUP_PLATFORM='container'), dict(MODULINKR_NATIVE_PC='1'),
                          dict(MODULINKR_SETUP_AUTO_PORT='0')]:
            with patch.dict(os.environ, variables):
                self.request(dict(action='check'), 404)
                self.assertNotIn('firstRadio', self.client.get('/api/setup').json())
        (self.root / 'pending-identity.json').touch()
        self.request(dict(action='check'), 404)
        self.release.assert_not_called()
        self.tool.write_flash.assert_not_called()


class FirstRadioUsbTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.tty = self.root / 'tty'
        self.devices = self.root / 'dev'
        self.devices.mkdir()
        self.port = self.devices / 'ttyUSB0'
        self.usb = self.root / '1-4'
        bus = self.usb / '1-4:1.0' / 'ttyUSB0'
        bus.mkdir(parents=True)
        (self.tty / self.port.name).mkdir(parents=True)
        (self.tty / self.port.name / 'device').symlink_to(bus)
        self.attrs = {'idVendor': '10c4', 'idProduct': 'ea60', 'serial': 'sample', 'devnum': '5'}
        for key, value in self.attrs.items():
            (self.usb / key).write_text(value)
        self.enterContext(patch.object(first, 'USB_ROOT', self.root))
        self.enterContext(patch.object(first, 'DEVICE_ROOT', self.devices))
        self.enterContext(patch.object(first, 'TTY_ROOT', self.tty))
        self.enterContext(patch.object(Path, 'is_char_device', return_value=True))
        self.enterContext(patch.object(radio_firmware, 'setup_device', return_value=['sample-device']))

    def test_single_usb_and_actual_socket_required(self):
        self.assertIsNone(first._device(self.port))
        self.port.touch()
        identity = first._device(self.port)
        self.assertEqual((identity['socket'], identity['number']), ('1-4', 5))
        self.assertNotEqual(identity['adapter'], 'sample')
        with self.assertRaisesRegex(setup_state.SetupError, 'identity'):
            first._device(self.devices / 'ttyUSB1')
        (self.devices / 'ttyACM0').touch()
        with self.assertRaisesRegex(setup_state.SetupError, 'ambiguous'):
            first._device(self.port)

    def test_wrong_adapter_missing_serial_and_incomplete_enumeration_are_refused(self):
        self.port.touch()
        for key, value in [('idVendor', '1234'), ('idProduct', 'ffff'), ('serial', ''), ('devnum', 'n/a')]:
            with self.subTest(key=key):
                (self.usb / key).write_text(value)
                with self.assertRaisesRegex(setup_state.SetupError, 'identity'):
                    first._device(self.port)
                (self.usb / key).write_text(self.attrs[key])
        (self.usb / 'serial').unlink()
        with self.assertRaisesRegex(setup_state.SetupError, 'identity'):
            first._device(self.port)
