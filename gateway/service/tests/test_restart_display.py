"""Comprueba el aviso de reinicio sin ejecutar órdenes de systemd."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gateway_service
import maintenance


class RestartDisplayTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for key, name in (('STATE', 'operation.json'), ('BOOT_ID', 'boot'), ('RECEIPT', 'receipt'), ('LOCK', 'lock')):
            self.enterContext(patch.object(maintenance, key, directory / name))
        maintenance.BOOT_ID.write_text('boot-a')
        maintenance.RECEIPT.touch()
        self.now = 50.0
        self.enterContext(patch.object(maintenance.time, 'monotonic', side_effect=lambda: self.now))
        self.enterContext(patch.object(maintenance.time, 'sleep', side_effect=self.advance))
        self.enterContext(patch.object(maintenance.os, 'geteuid', return_value=0))
        self.snapshot = {'boot': 'boot-a', 'web': {'id': 'w', 'active': True},
                         'communications': {'id': 'c', 'active': True}}
        self.enterContext(patch.object(maintenance, 'snapshot', return_value=self.snapshot))
        self.run = self.enterContext(patch.object(maintenance.subprocess, 'run'))
        self.gateway = gateway_service.GatewayService()
        self.gateway.web_settings_path = directory / 'web-settings.json'
        self.gateway.ser = Mock()
        self.gateway.ser.write.side_effect = len

    def advance(self, seconds):
        self.now += seconds

    def schedule(self):
        operation = maintenance.restart('gateway')['operation']
        self.assertNotIn('display_until', operation)
        return operation['id']

    def test_request_appears_only_after_scheduling_a_complete_reboot(self):
        def before_publication(*args, **kwargs):
            self.assertIsNone(maintenance.display_request())
        self.run.side_effect = before_publication
        op = self.schedule()
        self.assertEqual(maintenance.display_request(), op)
        command = self.run.call_args.args[0]
        self.assertIn('--on-active=3s', command)
        self.assertEqual(command[-3:], [maintenance.HELPER, 'finish-reboot', op])
        for target, unit in maintenance.TARGETS.items():
            with self.subTest(target=target):
                maintenance.STATE.unlink()
                maintenance.restart(target)
                self.assertIsNone(maintenance.display_request())
                self.assertEqual(self.run.call_args.args[0][-3:], [maintenance.SYSTEMCTL, 'restart', unit])
        previous = maintenance.STATE.read_bytes()
        self.snapshot['communications']['id'] = 'new-invocation'
        self.run.side_effect = subprocess.CalledProcessError(1, 'synthetic')
        with self.assertRaises(subprocess.CalledProcessError):
            self.schedule()
        self.assertEqual(maintenance.STATE.read_bytes(), previous)
        self.assertFalse(maintenance.STATE.with_suffix('.tmp').exists())
        self.assertIsNone(maintenance.display_request())

    def test_only_matching_panel_ack_completes_the_receipt_and_suppresses_wifi(self):
        op = self.schedule()
        expected = f'OLED_RESTART {op[:16]}\n'.encode('ascii')
        ack = f'[oled] id={op[:16]} state=restarting'
        wifi = self.enterContext(patch.object(gateway_service.wifi_recovery_client, 'request'))
        self.gateway.handle_rx_line(ack)
        self.assertFalse(maintenance.has_receipt(op))
        self.gateway.push_oled()
        self.gateway.ser.write.assert_called_once_with(expected)
        for message in ('[oled] id=123 state=restarting', '[oled] id=0000000000000000 state=restarting',
                        ack + ' trailing', ack.replace('restarting', 'ready')):
            self.gateway.handle_rx_line(message)
            self.assertFalse(maintenance.has_receipt(op))
        self.advance(1)
        self.gateway.push_oled()
        self.assertEqual(self.gateway.ser.write.call_count, 2)
        self.gateway.handle_rx_line(ack)
        self.assertTrue(maintenance.has_receipt(op))
        self.advance(1)
        self.gateway.push_oled()
        self.assertEqual(self.gateway.ser.write.call_count, 2)
        wifi.assert_not_called()
        scheduled_at = self.now
        maintenance.finish_reboot(op)
        self.assertEqual(self.now, scheduled_at)
        self.assertEqual(self.run.call_args.args[0], [maintenance.SYSTEMCTL, 'reboot'])
        maintenance.BOOT_ID.write_text('boot-b')
        self.advance(1)
        self.assertFalse(self.gateway._update_restart_display(self.now))
        self.assertIsNone(maintenance.display_request())

    def test_no_receipt_reboots_after_eight_seconds_and_failure_clears_display(self):
        op = self.schedule()
        maintenance.write_receipt('0' * 32)
        self.run.side_effect = subprocess.CalledProcessError(1, 'synthetic')
        with self.assertRaises(subprocess.CalledProcessError):
            maintenance.finish_reboot(op)
        self.assertAlmostEqual(self.now, 50 + maintenance.DISPLAY_WAIT_S)
        self.assertEqual(self.run.call_args.args[0], [maintenance.SYSTEMCTL, 'reboot'])
        self.assertIsNone(maintenance.display_request())
        operation = maintenance.status()['operation']
        self.assertEqual(operation['state'], 'timeout')
        self.assertNotIn('reboot_failed', operation)
        self.assertNotIn('display_until', operation)

    def test_absent_receipt_file_does_not_create_one_or_cancel_reboot(self):
        op = self.schedule()
        maintenance.RECEIPT.unlink()
        self.gateway._update_restart_display(self.now)
        with self.assertLogs(gateway_service.LOG, 'WARNING') as logs:
            self.gateway.handle_rx_line(f'[oled] id={op[:16]} state=restarting')
        self.assertIn('event=display.restart_receipt_failed', logs.output[0])
        self.assertFalse(maintenance.RECEIPT.exists())
        maintenance.finish_reboot(op)
        self.assertAlmostEqual(self.now, 50 + maintenance.DISPLAY_WAIT_S)
        self.assertEqual(self.run.call_args.args[0], [maintenance.SYSTEMCTL, 'reboot'])

    def test_request_during_wifi_lookup_supersedes_the_normal_oled_update(self):
        def request(_):
            self.schedule()
            self.advance(0.6)
        with patch.object(gateway_service.wifi_recovery_client, 'request', side_effect=request), \
             patch.object(gateway_service.wifi_recovery_client, 'hotspot_line', return_value=b'WIFI_AP example\n'):
            self.gateway.push_oled()
        operation_id = maintenance.display_request()
        self.gateway.ser.write.assert_called_once_with(f'OLED_RESTART {operation_id[:16]}\n'.encode('ascii'))

    def test_refresh_sends_the_latest_valid_locale_before_the_regular_status(self):
        with patch.object(gateway_service.wifi_recovery_client, 'request', return_value=None), \
             patch.object(self.gateway, '_oled_access', return_value=b'OLED_ACCESS https://gateway.local:8443 -\n'):
            for saved, expected in [(b'', b'es'), (b'{"locale":"ca-valencia"}', b'ca-valencia'),
                                    (b'{"locale":"oc-aranes"}', b'oc-aranes'), (b'{"locale":[]}', b'es'),
                                    (b'{"locale":"en\\nOLED bad"}', b'es'), (b'\xff', b'es')]:
                with self.subTest(saved=saved):
                    if saved:
                        self.gateway.web_settings_path.write_bytes(saved)
                    self.gateway.push_oled()
                    update = self.gateway.ser.write.call_args.args[0]
                    self.assertEqual(update.splitlines()[0], b'OLED_LOCALE ' + expected)
                    self.assertEqual(len(update.splitlines()), 2)
                    self.assertTrue(update.endswith(b'OLED_ACCESS https://gateway.local:8443 -\n'))

    def test_oled_uses_the_browser_origin_through_setup_and_operation(self):
        import os
        origin = 'https://192.0.2.74:9445'
        directory = self.gateway.web_settings_path.parent
        identity = directory / 'oled-identity.json'
        environment = {
            'MODULINKR_INSTALLATION_PLATFORM': 'container',
            'MODULINKR_SETUP_PLATFORM': 'container',
            'MODULINKR_SETUP_ORIGIN': origin,
            'MODULINKR_SETUP_DIRECTORY': str(directory),
            'MODULINKR_IDENTITY_CONFIG': str(identity),
        }
        with patch.dict(os.environ, environment), patch.object(self.gateway, '_lan_ips') as lan_ip, \
             patch.object(os, 'geteuid', side_effect=lambda: directory.stat().st_uid):
            state, _, _ = gateway_service.setup_state.configured()
            code = state.issue()
            self.assertTrue(self.gateway._oled_access().startswith(f'OLED_SETUP {origin} {code} '.encode()))
            state.redeem(code, 'es')
            self.assertEqual(self.gateway._oled_access(), f'OLED_INSTALLING {origin}\n'.encode())
            identity.write_text('{"public_origin":"https://gateway.example:9445"}')
            self.assertEqual(self.gateway._oled_access(), b'OLED_ACCESS https://gateway.example:9445 -\n')
            self.gateway.buf = Mock()
            self.gateway.buf.conn.execute.return_value.fetchone.return_value = (2, 3, 98)
            with patch.object(gateway_service.time, 'time', return_value=100):
                self.assertEqual(self.gateway._oled_access(), b'OLED_ACCESS https://gateway.example:9445 2 3\n')
            lan_ip.assert_not_called()
        with patch.dict(os.environ, {'MODULINKR_INSTALLATION_PLATFORM': 'native'}), \
             patch.object(self.gateway, '_lan_ips', return_value=''):
            self.assertEqual(self.gateway._oled_access(), b'OLED_ACCESS -\n')

    def test_oled_follows_only_authorized_addresses_on_the_live_physical_links(self):
        identity = self.gateway.web_settings_path.parent / 'wired.json'
        identity.write_text('{"public_origin":"https://192.0.2.20"}')
        env = {'MODULINKR_INSTALLATION_PLATFORM': 'native', 'MODULINKR_IDENTITY_CONFIG': str(identity),
               'MODULINKR_MANAGEMENT_IPV4': '192.0.2.20,192.0.2.10'}
        networks = [{'name': 'wlan0', 'kind': 'wifi', 'connected': True, 'addresses': [{'address': '192.0.2.20'}]},
                    {'name': 'eth0', 'kind': 'ethernet', 'connected': True, 'addresses': [{'address': '192.0.2.10'}]}]
        with patch.dict('os.environ', env), patch.object(self.gateway, '_lan_ips') as addresses:
            addresses.return_value = gateway_service.setup_state.physical_addresses(networks)
            self.assertEqual(self.gateway._oled_access(), b'OLED_ACCESS https://192.0.2.10 -\n')
            addresses.return_value = ('192.0.2.20',)
            self.assertEqual(self.gateway._oled_access(), b'OLED_ACCESS https://192.0.2.20 -\n')
            addresses.return_value = ('192.0.2.66',)
            self.assertEqual(self.gateway._oled_access(), b'OLED_ACCESS -\n')

    def test_counts_expire_instead_of_showing_zero(self):
        self.gateway.buf = Mock()
        row = self.gateway.buf.conn.execute.return_value.fetchone
        with patch.object(gateway_service.time, 'time', return_value=100):
            row.return_value = (2, 3, 64)
            self.assertIsNone(self.gateway._node_counts())
            row.return_value = (0, 0, 99)
            self.assertEqual(self.gateway._node_counts(), (0, 0))
            row.return_value = (None, None, 100)
            self.assertIsNone(self.gateway._node_counts())

    def test_short_oled_write_records_failure_and_retries_next_refresh(self):
        hotspot = b'WIFI_AP example\n'
        with patch.object(gateway_service.wifi_recovery_client, 'request', return_value=None), \
             patch.object(gateway_service.wifi_recovery_client, 'hotspot_line', return_value=hotspot), \
             patch.object(self.gateway, '_record_wifi_display') as record:
            self.gateway.ser.write.side_effect = (1, len(b'OLED_LOCALE es\n' + hotspot))
            self.gateway.push_oled()
            record.assert_called_once_with('unavailable', 'write_failed')
            self.gateway.push_oled()
            record.assert_called_with('unavailable', 'sent')

    def test_delayed_matching_receipt_ends_the_wait_immediately(self):
        op = self.schedule()
        def confirm_after_one_second(seconds):
            self.advance(seconds)
            if self.now >= 51:
                maintenance.write_receipt(op)
        with patch.object(maintenance.time, 'sleep', side_effect=confirm_after_one_second):
            maintenance.finish_reboot(op)
        self.assertAlmostEqual(self.now, 51)
        self.assertEqual(self.run.call_args.args[0], [maintenance.SYSTEMCTL, 'reboot'])

    def test_stale_boot_expired_or_unpublished_state_cannot_demand_a_display(self):
        op = self.schedule()
        self.assertTrue(self.gateway._update_restart_display(self.now))
        self.advance(maintenance.DISPLAY_LIFETIME_S)
        self.gateway.handle_rx_line(f'[oled] id={op[:16]} state=restarting')
        self.assertFalse(maintenance.has_receipt(op))
        self.assertFalse(self.gateway._update_restart_display(self.now))
        self.now = 51
        maintenance.BOOT_ID.write_text('boot-b')
        self.assertIsNone(maintenance.display_request())
        with self.assertRaises(RuntimeError):
            maintenance.finish_reboot(op)
        maintenance.BOOT_ID.write_text('boot-a')
        with self.assertRaises(RuntimeError):
            maintenance.finish_reboot('0' * 32)
        with patch.object(maintenance.os, 'geteuid', return_value=1000), self.assertRaises(PermissionError):
            maintenance.finish_reboot(op)
        operation = json.loads(maintenance.STATE.read_text())
        operation.pop('display_until')
        maintenance.stage_state(operation).replace(maintenance.STATE)
        self.assertIsNone(maintenance.display_request())
        self.assertEqual(self.run.call_count, 1)
