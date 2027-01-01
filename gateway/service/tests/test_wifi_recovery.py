"""Pruebas sin interfaces reales ni cambios en NetworkManager."""
import io
import json
import logging
import os
from pathlib import Path
import socket
import struct
import sqlite3
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from gateway_diagnostics import DiagnosticStore
import wifi_recovery as recovery
import wifi_recovery_client as client
from network_config import ChangeController


class Manager:
    interface = 'wlan0'

    def __init__(self):
        self.observation = dict(uuid='', mode='', connected=False, ip='')
        self.activations = 0
        self.retries = []
        self.fail_activation = False
        self.previous = '11111111-1111-4111-8111-111111111111'
        self.clients = 0
        self.deactivations = []
        self.retry_observation = None

    def observe(self):
        return self.observation.copy()

    def previous_profile(self, excluded):
        return self.previous

    def activate(self, path, identifier):
        if self.fail_activation:
            raise recovery.NetworkFailure('simulated_failure')
        self.activations += 1
        self.keyfile = path
        self.observation = dict(uuid=identifier, mode='ap', connected=True, ip='10.42.0.1')

    def deactivate(self, identifier, preserve_profile=False):
        self.deactivations.append(identifier)
        self.observation = dict(uuid='', mode='', connected=False, ip='')
        if not preserve_profile:
            self.keyfile.unlink(missing_ok=True)

    def retry(self, identifier):
        self.retries.append(identifier)
        if self.retry_observation is not None:
            self.observation = self.retry_observation.copy()

    def client_count(self):
        return self.clients

    def associated_client(self, address):
        return address == '10.42.0.10'

    def command(self, args, **kwargs):
        return ''


class ProfileManager:
    def __init__(self, manager):
        self.manager = manager
        self.present = False
        self.saved = False
        self.activations = 0
        self.previous = None
        self.deadline = 0

    def active_uuid(self, _interface):
        return self.manager.observation['uuid']

    def checkpoint(self, _interface, timeout):
        self.previous = self.manager.observation.copy()
        self.present = True
        self.timeout = timeout
        return '/checkpoint/1'

    def checkpoint_deadline(self, _path):
        return self.deadline

    def checkpoint_exists(self, _path):
        return self.present

    def temporary(self, _profile):
        return dict(profile_path='/connection/2', uuid='temporary-client', priority=1)

    def activate(self, operation):
        self.activations += 1
        self.manager.observation = dict(uuid=operation['uuid'], mode='infrastructure', connected=False, ip='')

    def connected(self, _interface, identifier):
        observation = self.manager.observation
        return observation['uuid'] == identifier and observation['connected']

    def persistent(self, _operation):
        return self.saved

    def confirm(self, _operation):
        self.saved = True
        self.present = False

    def rollback(self, _checkpoint):
        self.manager.observation = self.previous
        self.present = False


class WifiRecoveryTests(unittest.TestCase):
    def setUp(self):
        client._failures.clear()
        recovery._last_errors.clear()
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.manager = Manager()
        self.now = 0
        self.keyfile = self.root / 'recovery.nmconnection'
        self.network_path = self.root / 'network' / 'state.json'
        self.profiles = ProfileManager(self.manager)
        self.controller = self.new_controller()

    def new_controller(self):
        return recovery.Recovery(self.manager, self.root, self.keyfile, 'test-machine', lambda: self.now,
                                 network_path=self.network_path, profile_manager=lambda: self.profiles)

    def provision_clock(self):
        return patch.object(recovery, 'ChangeController',
                            side_effect=lambda backend, path, **kwargs: ChangeController(backend, path, lambda: self.now, **kwargs))

    def tearDown(self):
        self.directory.cleanup()

    def test_wired_management_prevents_hotspot_until_the_last_link_fails(self):
        with patch.dict(os.environ, {'MODULINKR_MANAGEMENT_IPV4': '192.0.2.10,192.0.2.20'}), \
                patch.object(recovery, 'connected_addresses', return_value=('192.0.2.10',)) as addresses:
            self.activate()
            self.assertEqual(self.manager.activations, 0)
            addresses.assert_called_with(ethernet_only=True)
            addresses.return_value = ('192.0.2.99',)
            self.controller.tick()
            self.now += recovery.TIMEOUT - 1
            self.controller.tick()
            self.assertEqual(self.manager.activations, 0)
            self.now += 1
            self.controller.tick()
            self.assertEqual(self.manager.activations, 1)

    def test_idle_hotspot_closes_after_ethernet_returns_but_preserves_connected_clients(self):
        self.activate()
        with patch.object(recovery, 'wired_management', return_value=True):
            self.manager.clients = 1
            self.controller.tick()
            self.assertEqual(self.controller.status()['phase'], 'hotspot')
            self.manager.clients = 0
            self.controller.tick()
            self.assertEqual(self.controller.status()['phase'], 'waiting')
            self.assertFalse(self.keyfile.exists())
            self.assertEqual(len(self.manager.deactivations), 1)
            self.assertEqual(self.manager.retries, [])

    def activate(self):
        self.controller.tick()
        self.now = 300
        self.controller.tick()

    def provision(self, *, submit=False, **kwargs):
        data = dict(peer='10.42.0.10', local='10.42.0.1', ssid='Red de prueba', password='fixture-only')
        data.update(kwargs)
        return self.controller.provision(data, submit=submit)

    def test_provision_requires_current_hotspot_destination_and_associated_station(self):
        self.assertEqual(self.provision(), dict(allowed=False))
        self.activate()
        self.assertEqual(self.provision(), dict(allowed=True, state='idle'))
        self.assertEqual(self.provision(local='192.0.2.7'), dict(allowed=False))
        self.assertEqual(self.provision(peer='10.42.0.11'), dict(allowed=False))
        self.manager.observation['uuid'] = 'foreign-access-point'
        self.assertEqual(self.provision(submit=True), dict(allowed=False))
        self.assertFalse(self.network_path.exists())

    def test_provision_checks_neighbor_and_station_on_the_ap_interface(self):
        address, mac = '10.42.0.10', 'a0:b1:c2:d3:e4:f5'
        neighbor = dict(dst=address, lladdr=mac, state=['REACHABLE'])
        station = SimpleNamespace(returncode=0, stdout=f'Station {mac} (on wlan0)\n')
        for entry, station_result, expected in (
            (neighbor, station, True),
            (dict(neighbor, state=['FAILED']), station, False),
            (dict(neighbor, dst='10.42.0.23'), station, False),
            (neighbor, SimpleNamespace(returncode=0, stdout=''), False),
        ):
            with self.subTest(entry=entry, station_result=station_result):
                runner = Mock(side_effect=[SimpleNamespace(returncode=0, stdout=json.dumps([entry])), station_result])
                self.assertEqual(recovery.NetworkManager('wlan0', runner).associated_client(address), expected)
                self.assertEqual(runner.call_args_list[0].args[0], ['ip', '-4', '-j', 'neigh', 'show', 'to', address, 'dev', 'wlan0'])
                if expected:
                    self.assertEqual(runner.call_args_list[1].args[0], ['iw', 'dev', 'wlan0', 'station', 'dump'])

    def test_socket_provision_uid_cannot_read_hotspot_password(self):
        handler = recovery.ControlHandler.__new__(recovery.ControlHandler)
        handler.request = Mock()
        handler.request.getsockopt.return_value = struct.pack('3i', 1, 4321, 1)
        handler.server = SimpleNamespace(allowed_uid=1234, provision_uid=4321, recovery=Mock())
        handler.server.recovery.provision.return_value = dict(allowed=True, state='idle')
        with patch.object(socket, 'SO_PEERCRED', 17, create=True):
            handler.rfile, handler.wfile = io.BytesIO(b'status\n'), io.BytesIO()
            handler.handle()
            self.assertEqual(json.loads(handler.wfile.getvalue()), dict(error='invalid_command'))
            handler.server.recovery.status.assert_not_called()
            payload = dict(peer='10.42.0.10', local='10.42.0.1')
            handler.rfile = io.BytesIO(b'provision_status ' + json.dumps(payload).encode() + b'\n')
            handler.wfile = io.BytesIO()
            handler.handle()
            self.assertEqual(json.loads(handler.wfile.getvalue()), dict(allowed=True, state='idle'))
            handler.server.recovery.provision.assert_called_once_with(payload, submit=False)

    def test_provision_is_queued_and_confirmed_only_with_candidate_ipv4(self):
        self.activate()
        self.assertEqual(self.provision(submit=True, ssid=''), dict(allowed=True, error='invalid', field='ssid'))
        self.assertEqual(self.provision(submit=True), dict(allowed=True, state='connecting'))
        self.assertEqual(self.provision(submit=True), dict(allowed=True, error='busy'))
        self.assertFalse(self.controller.request_retry())
        self.controller.tick()
        self.assertEqual(self.profiles.activations, 0)
        self.assertTrue(self.keyfile.exists())
        self.now += recovery.PROVISION_RESPONSE_DELAY
        self.profiles.deadline = self.now + recovery.PROVISION_TIMEOUT
        with self.provision_clock():
            self.controller.tick()
            self.assertEqual(self.profiles.activations, 1)
            self.assertEqual(self.profiles.timeout, recovery.PROVISION_TIMEOUT)
            self.assertNotIn('fixture-only', self.network_path.read_text())
            self.assertNotIn('Red de prueba', self.network_path.read_text())
            self.controller.tick()
            self.assertTrue(self.keyfile.exists())
            self.assertFalse(self.profiles.saved)
            self.manager.observation.update(uuid='unexpected-client', connected=True, ip='192.0.2.8')
            self.controller.tick()
            self.assertFalse(self.profiles.saved)
            self.manager.observation.update(uuid='temporary-client', ip='192.0.2.7')
            self.controller.tick()
            self.controller.tick()
        self.assertTrue(self.profiles.saved)
        self.assertFalse(self.keyfile.exists())
        self.assertEqual(self.controller.status()['phase'], 'connected')
        self.assertEqual(self.controller.previous, 'temporary-client')

    def test_provision_failure_restores_previous_hotspot_and_keeps_password_after_restart(self):
        self.activate()
        password = self.controller.status()['password']
        self.assertEqual(self.provision(submit=True), dict(allowed=True, state='connecting'))
        self.now += recovery.PROVISION_RESPONSE_DELAY
        self.profiles.deadline = self.now + recovery.PROVISION_TIMEOUT
        with self.provision_clock():
            self.controller.tick()
            self.controller = self.new_controller()
            self.manager.observation.update(nm_state=120)
            self.controller.tick()
        self.assertFalse(self.profiles.saved)
        self.assertFalse(self.profiles.present)
        self.assertEqual(self.controller.status()['password'], password)
        self.assertEqual(self.provision(), dict(allowed=True, state='failed'))
        self.assertEqual(self.provision(submit=True), dict(allowed=True, state='connecting'))

    def test_expired_checkpoint_without_hotspot_still_recovers_same_key(self):
        self.activate()
        password = self.controller.status()['password']
        self.provision(submit=True)
        self.now += recovery.PROVISION_RESPONSE_DELAY
        self.profiles.deadline = self.now + recovery.PROVISION_TIMEOUT
        with self.provision_clock():
            self.controller.tick()
            self.profiles.present = False
            self.now = self.profiles.deadline
            self.controller.tick()
        self.assertEqual(self.manager.activations, 2)
        self.assertEqual(self.controller.status()['password'], password)
        self.assertEqual(self.provision(), dict(allowed=True, state='failed'))

    def test_trial_connection_preserves_hotspot_and_previous_profile_until_confirmed(self):
        self.activate()
        previous = self.controller.previous
        self.manager.observation = dict(uuid='temporary-profile', mode='infrastructure', connected=True, ip='192.0.2.7')
        with patch.object(recovery, 'network_change_pending', return_value=True):
            self.controller.tick()
        self.assertTrue(self.keyfile.exists())
        self.assertEqual(self.controller.previous, previous)
        self.assertEqual(self.controller.status()['ip'], '192.0.2.7')
        with patch.object(recovery, 'network_change_pending', return_value=False):
            self.controller.tick()
        self.assertFalse(self.keyfile.exists())
        self.assertEqual(self.controller.previous, 'temporary-profile')

    def test_password_has_uniform_choices_and_unambiguous_groups(self):
        with patch.object(recovery.secrets, 'choice', wraps=recovery.secrets.choice) as choice:
            password = recovery.generate_password()
        self.assertEqual(choice.call_count, 13)
        self.assertEqual(len(recovery.ALPHABET), 32)
        self.assertEqual([len(group) for group in password.split('-')], [4, 4, 5])
        self.assertTrue(set(password.replace('-', '')) <= set(recovery.ALPHABET))
        self.assertFalse(set(password) & set('OI01'))

    def test_five_minutes_are_continuous_and_boundary_is_exact(self):
        self.controller.tick()
        self.now = 299.99
        self.controller.tick()
        self.assertEqual(self.manager.activations, 0)
        self.now = 300
        self.controller.tick()
        self.assertEqual(self.manager.activations, 1)
        self.assertEqual(self.controller.status()['phase'], 'hotspot')

    def test_reconnection_cancels_previous_countdown(self):
        self.controller.tick()
        self.now = 250
        self.manager.observation = dict(uuid=self.manager.previous, mode='infrastructure', connected=True, ip='192.168.1.2')
        self.controller.tick()
        self.now = 260
        self.manager.observation = dict(uuid='', mode='', connected=False, ip='')
        self.controller.tick()
        self.now = 559
        self.controller.tick()
        self.assertEqual(self.manager.activations, 0)
        self.now = 560
        self.controller.tick()
        self.assertEqual(self.manager.activations, 1)

    def test_a_profile_without_ip_does_not_confirm_recovery(self):
        self.manager.observation = dict(uuid=self.manager.previous, mode='infrastructure', connected=False, ip='')
        self.activate()
        self.assertEqual(self.manager.activations, 1)

    def test_uplink_events_cover_only_observed_station_outages(self):
        up = dict(uuid=self.manager.previous, mode='infrastructure', connected=True, ip='192.0.2.7',
                  nm_state=100, ipv4_present=True)
        down = dict(uuid='', mode='', connected=False, ip='', nm_state=30, nm_reason=7, ipv4_present=False)
        with self.assertLogs(recovery.LOG, level='INFO') as logs:
            self.controller.tick()
            self.manager.observation = up
            self.now = 2
            self.controller.tick()
            with patch.object(recovery, 'station_radio_metrics', return_value=(-49, 10)), \
                    patch.object(recovery, 'read_station_sample', return_value=None), \
                    patch.object(recovery.time, 'monotonic', return_value=3):
                self.controller.station_metrics.sample(self.manager.interface)
            self.manager.observation = down
            self.now = 5
            self.controller.tick()
            self.now = 20
            self.controller.tick()
            self.manager.observation = dict(up, mode='ap')
            self.controller.tick()
            self.manager.observation = up
            self.now = 25
            self.controller.tick()
            self.controller.tick()
            self.manager.observation = down
            self.now = 26
            self.controller.tick()
            self.manager.observation = up
            self.now = 27
            self.controller.tick()
        events = [line.split('event=', 1)[1] for line in logs.output if 'event=wifi.uplink.' in line]
        unknown_station = (' station_samples=0 station_span_ms=0 station_last_age_ms=unknown '
                           'tx_retries_total=unknown tx_retries_delta=unknown tx_failed_total=unknown '
                           'tx_failed_delta=unknown tx_bitrate_mbps=unknown rx_bitrate_mbps=unknown')
        self.assertEqual(events, [
            'wifi.uplink.lost nm_state=30 nm_reason=7 ipv4_present=0 signal_status=fresh last_signal_dbm=-49 '
            'last_signal_age_ms=2000 discard_retries_total=10 discard_retries_age_ms=2000' + unknown_station,
            'wifi.uplink.restored nm_state=100 ipv4_present=1 outage_ms=20000',
            'wifi.uplink.lost nm_state=30 nm_reason=7 ipv4_present=0 signal_status=unavailable last_signal_dbm=unknown '
            'last_signal_age_ms=unknown discard_retries_total=unknown discard_retries_age_ms=unknown' + unknown_station,
            'wifi.uplink.restored nm_state=100 ipv4_present=1 outage_ms=1000'])

    def test_radio_metrics_are_optional_and_belong_to_one_station_connection(self):
        path = self.root / 'wireless'
        self.assertEqual(recovery.station_radio_metrics('wlan0', path), (None, None))
        for level, retries, expected in [
            ('-66.', '10', (-66, 10)), ('-66', '10', (None, 10)), ('60.', '10', (None, 10)),
            ('-256.', '10', (None, 10)), ('0.', '10', (None, 10)), ('-2.invalid', '10', (None, 10)),
            ('-63.', '4294967296', (-63, None)), ('-63.', '1x', (-63, None)), ('-63.', '0', (-63, 0))
        ]:
            path.write_text('wlan1: 0000 50. -84. -256 0 0 0 0 0 0\n'
                            f'wlan0: 0000 44. {level} -256 0 0 0 {retries} 0 0\n')
            self.assertEqual(recovery.station_radio_metrics('wlan0', path), expected)
        sampler = self.controller.station_metrics
        sampler.window = object()

        def late_read(_interface):
            sampler.window = object()
            return -55, 12

        with patch.object(recovery, 'station_radio_metrics', side_effect=late_read):
            sampler.sample('wlan0')
        self.assertIsNone(sampler.level)
        self.assertIsNone(sampler.retries)

    def test_signal_expires_without_discarding_newer_retry_counter(self):
        self.manager.observation = dict(uuid=self.manager.previous, mode='infrastructure', connected=True, ip='192.0.2.7')
        self.controller.observe()
        for now, metrics in [(0, (-66, 0)), (20, (None, 10))]:
            with patch.object(recovery, 'station_radio_metrics', return_value=metrics), \
                    patch.object(recovery, 'read_station_sample', return_value=None), \
                    patch.object(recovery.time, 'monotonic', return_value=now):
                self.controller.station_metrics.sample(self.manager.interface)
        self.now = 30
        self.manager.observation = dict(uuid='', mode='', connected=False, ip='')
        with self.assertLogs(recovery.LOG, level='WARNING') as logs:
            self.controller.observe()
        self.assertIn('signal_status=stale last_signal_dbm=unknown last_signal_age_ms=30000 '
                      'discard_retries_total=10 discard_retries_age_ms=10000', logs.output[0])

    def test_station_dump_accepts_independent_counters_and_rates_without_logging_the_peer(self):
        peer = '02:00:00:00:00:01'
        body = (f'Station {peer} (on wlan0)\n\tsignal: -67 dBm\n\ttx failed: 4473\n'
                '\ttx bitrate: 72.2 MBit/s MCS 7 short GI\n\trx bitrate: 1.0 MBit/s\n')
        with patch.object(recovery.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=body)) as read:
            sample = recovery.read_station_sample('wlan0')
        self.assertEqual(sample, recovery.StationSample(peer, None, None, 4473, '72.2', '1.0'))
        self.assertEqual(read.call_args.args[0], ['iw', 'dev', 'wlan0', 'station', 'dump'])
        self.assertEqual(read.call_args.kwargs['timeout'], 2)
        self.manager.observation = dict(uuid=self.manager.previous, mode='infrastructure', connected=True, ip='192.0.2.7')
        self.controller.observe()
        metrics = self.controller.station_metrics
        with patch.object(recovery, 'station_radio_metrics', return_value=(-67, 0)), \
                patch.object(recovery, 'read_station_sample', side_effect=[
                    recovery.StationSample(peer, None, None, 4470, '24.0', None), sample]), \
                patch.object(recovery.time, 'monotonic', side_effect=[0, 0, 10, 10]):
            metrics.sample('wlan0')
            metrics.sample('wlan0')
        self.manager.observation = dict(uuid='', mode='', connected=False, ip='')
        self.now = 18
        with self.assertLogs(recovery.LOG, level='WARNING') as loss:
            self.controller.observe()
            self.controller.observe()
        self.assertEqual(len(loss.output), 1)
        self.assertNotIn(peer, loss.output[0])
        self.assertIn('station_samples=2 station_span_ms=10000 station_last_age_ms=8000 '
                      'tx_retries_total=unknown tx_retries_delta=unknown tx_failed_total=4473 '
                      'tx_failed_delta=3 tx_bitrate_mbps=72.2 rx_bitrate_mbps=1.0', loss.output[0])

    def test_station_history_is_limited_and_resets_without_crossing_associations_or_counter_resets(self):
        metrics = self.controller.station_metrics
        metrics.window = object()

        def add(now, retries, failed, peer='peer1', connected_s=None):
            metrics.record_station(metrics.window, now, recovery.StationSample(peer, connected_s, retries, failed, '6', None))

        for now in range(0, 101, 10):
            add(now, now + 10, now)
        self.assertEqual(metrics.station_summary(100)[:7], (7, 60000, 0, 110, 60, 100, 60))
        add(110, 1, 101)
        self.assertEqual(metrics.station_summary(110)[:7], (1, 0, 0, 1, 'unknown', 101, 'unknown'))
        add(120, 3, 102, 'peer2', 50)
        self.assertEqual(metrics.station_summary(120)[0], 1)
        add(130, 5, 105, 'peer2', 60)
        self.assertEqual(metrics.station_summary(130)[0], 2)
        add(140, 6, 106, 'peer2', 2)
        self.assertEqual(metrics.station_summary(140)[0], 1)
        metrics.record_station(metrics.window, 150, None)
        self.assertEqual(metrics.station_summary(151)[2], 11000)
        add(160, 7, 107, 'peer2', 22)
        self.assertEqual(metrics.station_summary(160)[0], 1)
        self.assertEqual(metrics.station_summary(222)[0], 0)
        metrics.window = object()
        self.assertEqual(metrics.station_summary(160)[0], 0)

    def test_optional_station_read_handles_unavailable_tools_ambiguous_output_and_late_results(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired('iw', 2)):
            with patch.object(recovery.subprocess, 'run', side_effect=error):
                self.assertIsNone(recovery.read_station_sample('wlan0'))
        line = 'Station 02:00:00:00:00:01 (on wlan0)\n'
        for output in ('', line * 2, line.replace('wlan0', 'wlan1'), line + 'tx failed: 1\ntx failed: 2'):
            with patch.object(recovery.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=output)):
                self.assertIsNone(recovery.read_station_sample('wlan0'))
        metrics = self.controller.station_metrics
        metrics.window = object()

        def new_association(_):
            metrics.window = object()
            return recovery.StationSample('peer', None, 3, 1, '12', None)

        with patch.object(recovery, 'station_radio_metrics', return_value=(-54, 0)), \
                patch.object(recovery, 'read_station_sample', side_effect=new_association):
            metrics.sample('wlan0')
        self.assertEqual(metrics.station_summary(time.monotonic())[0], 0)

    def test_nm_observation_separates_present_ipv4_and_optional_numeric_reason(self):
        for state, reason_line, ip, expected in [
            ('30', 'GENERAL.REASON:7 (Interface state changed)', '0.0.0.0/0', (30, 7, False, False)),
            ('100', 'GENERAL.REASON:0 (No reason given)', '169.254.1.1/16', (100, 0, True, False)),
            ('100', '', '192.0.2.4/24', (100, 'unknown', True, True)),
            ('bad', 'GENERAL.REASON:bad reason', '192.0.2.4/24', ('unknown', 'unknown', True, False))
        ]:
            output = f'GENERAL.STATE:{state}\n{reason_line}\nIP4.ADDRESS[1]:{ip}\nGENERAL.CONNECTION:private-profile'
            runner = Mock(return_value=SimpleNamespace(returncode=0, stdout=output, stderr=''))
            obs = recovery.NetworkManager('wlan0', runner).observe()
            self.assertEqual((obs['nm_state'], obs['nm_reason'], obs['ipv4_present'], obs['connected']), expected)
            self.assertEqual(runner.call_count, 1)
            self.assertEqual(runner.call_args[0][0][-4:], ['GENERAL,IP4.ADDRESS', 'device', 'show', 'wlan0'])
            self.assertNotIn('private-profile', str(obs))

    def test_uplink_records_are_retained_in_the_diagnostics_database(self):
        up = dict(uuid=self.manager.previous, mode='infrastructure', connected=True, ip='192.0.2.7', nm_state=100)
        with self.assertLogs(recovery.LOG, level='INFO') as logs:
            self.manager.observation = up
            self.controller.observe()
            self.manager.observation = dict(uuid='', mode='', connected=False, ip='', nm_state=20, nm_reason=0)
            self.controller.observe()
            self.now = 9
            self.manager.observation = up
            self.controller.observe()
        formatter = logging.Formatter('%(asctime)sZ %(levelname)-8s %(name)-24s %(message)s',
                                      datefmt='%Y-%m-%dT%H:%M:%S')
        formatter.converter = time.gmtime
        store = DiagnosticStore(self.root / 'diagnostic.sqlite')
        messages = []
        for index, record in enumerate(logs.records):
            message = formatter.format(record)
            messages.append(message)
            store.ingest({'MESSAGE': message, '__CURSOR': str(index), '_BOOT_ID': 'boot',
                          '__REALTIME_TIMESTAMP': str(int(record.created * 1000000)),
                          '_SYSTEMD_UNIT': 'modulinkr-wifi-recovery.service'}, now=record.created)
        with store.connect() as conn:
            saved = [row[0] for row in conn.execute('SELECT message FROM diagnostic_lines ORDER BY id')]
        self.assertEqual(saved, messages)
        self.assertEqual(len(saved), 2)
        self.assertRegex(saved[0], r'Z WARNING\s+modulinkr\.wifi\s+event=wifi\.uplink\.lost nm_state=20 nm_reason=0 ')
        self.assertRegex(saved[1], r'Z INFO\s+modulinkr\.wifi\s+event=wifi\.uplink\.restored .*outage_ms=9000$')
        for message in saved:
            self.assertNotIn(up['uuid'], message)
            self.assertNotIn(up['ip'], message)

    def test_password_is_stable_while_hotspot_stays_active(self):
        self.activate()
        self.manager.clients = 1
        password = self.controller.status()['password']
        for moment in (301, 600, 1200):
            self.now = moment
            self.controller.tick()
            self.assertEqual(self.controller.status()['password'], password)
        self.assertEqual(self.manager.activations, 1)

    def test_automatic_retry_runs_every_five_minutes_and_restores_the_same_key(self):
        self.activate()
        password = self.controller.status()['password']
        keyfile = self.keyfile.read_bytes()
        self.now = 599.99
        self.controller.tick()
        self.assertEqual(self.manager.retries, [])
        for moment in (600, 900):
            self.now = moment
            self.controller.tick()
            self.assertEqual(self.controller.status()['phase'], 'hotspot')
            self.assertEqual(self.controller.status()['password'], password)
            self.assertEqual(self.keyfile.read_bytes(), keyfile)
            self.now += 299.99
            self.controller.tick()
        self.assertEqual(self.manager.retries, [self.manager.previous] * 2)
        self.assertEqual(self.manager.activations, 3)

    def test_timer_defers_for_clients_and_resumes_when_they_leave(self):
        self.activate()
        self.now = 600
        self.manager.clients = 2
        with self.assertLogs(recovery.LOG, level='INFO') as logs:
            self.controller.tick()
            self.controller.tick()
        self.assertEqual(self.manager.deactivations, [])
        self.assertEqual(sum('reason=clients_connected clients=2' in line for line in logs.output), 1)
        self.manager.clients = 0
        self.controller.tick()
        self.assertEqual(self.manager.retries, [self.manager.previous])

    def test_timer_does_not_close_hotspot_when_client_count_is_unknown(self):
        self.activate()
        self.now = 600
        for count in (None, -1, True):
            with self.subTest(count=count):
                self.manager.clients = count
                self.controller.tick()
        with patch.object(self.manager, 'client_count', side_effect=recovery.NetworkFailure('wifi_clients_unavailable')):
            self.controller.tick()
        self.assertEqual(self.manager.deactivations, [])
        self.assertEqual(self.controller.status()['phase'], 'hotspot')

    def test_timer_checks_all_interfaces_and_rechecks_after_counting_clients(self):
        self.activate()
        self.now = 600
        for answers in ([False, True], [False, False, True]):
            with self.subTest(answers=answers), patch.object(recovery, 'network_change_pending', side_effect=answers):
                self.controller.tick()
        self.assertEqual(self.manager.deactivations, [])
        with patch.object(recovery, 'network_change_pending', return_value=True):
            self.controller.tick()
        self.assertEqual(self.manager.deactivations, [])

    def test_timer_with_no_saved_profile_keeps_hotspot(self):
        self.activate()
        self.controller.previous = ''
        self.now = 600
        self.controller.tick()
        self.assertEqual(self.manager.deactivations, [])

    def test_successful_timer_reconnect_cleans_up_hotspot(self):
        self.activate()
        self.manager.retry_observation = dict(uuid=self.manager.previous, mode='infrastructure', connected=True, ip='192.0.2.7')
        self.now = 600
        self.controller.tick()
        self.assertEqual(self.controller.status()['phase'], 'connected')
        self.assertEqual(self.controller.status()['ip'], '192.0.2.7')
        self.assertEqual(self.controller.status()['password'], '')
        self.assertFalse(self.keyfile.exists())
        self.assertEqual(self.manager.activations, 1)

    def test_configuration_started_during_retry_delays_hotspot_restoration(self):
        self.activate()
        password = self.controller.status()['password']
        self.now = 600
        with patch.object(recovery, 'network_change_pending', side_effect=[False, False, False, True]):
            self.controller.tick()
        self.assertEqual(self.controller.status()['phase'], 'reconnecting')
        self.assertTrue(self.keyfile.exists())
        with patch.object(recovery, 'network_change_pending', return_value=True):
            self.controller.tick()
        self.assertEqual(self.manager.activations, 1)
        self.controller.tick()
        self.assertEqual(self.controller.status()['password'], password)
        self.assertEqual(self.manager.activations, 2)

    def test_failed_hotspot_restore_retries_after_thirty_seconds_with_same_key(self):
        self.activate()
        password = self.controller.status()['password']
        self.manager.fail_activation = True
        self.now = 600
        self.controller.tick()
        self.assertTrue(self.controller.restore_pending)
        self.assertEqual(self.controller.status()['password'], '')
        self.manager.fail_activation = False
        self.now = 629.99
        self.controller.tick()
        self.assertEqual(self.manager.activations, 1)
        self.now = 630
        self.controller.tick()
        self.assertEqual(self.controller.status()['password'], password)

    def test_daemon_restart_during_retry_restores_same_hotspot(self):
        self.activate()
        password = self.controller.status()['password']
        self.now = 600
        with patch.object(self.manager, 'observe', side_effect=[self.manager.observation.copy(), recovery.NetworkFailure('networkmanager_unavailable')]):
            with self.assertRaises(recovery.NetworkFailure):
                self.controller.tick()
        self.assertEqual(self.controller.status()['phase'], 'reconnecting')
        restarted = recovery.Recovery(self.manager, self.root, self.keyfile, 'test-machine', lambda: self.now)
        restarted.tick()
        self.assertEqual(restarted.status()['password'], password)

    def test_failure_logs_hide_exception_details_and_limit_repeated_errors(self):
        with self.assertLogs(recovery.LOG, level='WARNING') as logs:
            recovery.log_failure('wifi.recovery.observation_failed', recovery.NetworkFailure('private-fixture'))
            recovery.log_failure('wifi.recovery.observation_failed', recovery.NetworkFailure('private-fixture'))
        self.assertEqual(len(logs.output), 1)
        self.assertIn('reason=NetworkFailure', logs.output[0])
        self.assertNotIn('private-fixture', logs.output[0])

    def test_foreign_hotspot_during_retry_is_not_replaced(self):
        self.activate()
        self.manager.retry_observation = dict(uuid=self.manager.previous, mode='ap', connected=True, ip='10.42.0.2')
        self.now = 600
        self.controller.tick()
        self.assertEqual(self.controller.status()['phase'], 'unmanaged')
        self.assertEqual(self.manager.activations, 1)

    def test_own_hotspot_without_ip_does_not_expose_key_or_retry(self):
        self.activate()
        self.manager.observation.update(ip='', connected=False)
        self.now = 600
        self.controller.tick()
        self.assertEqual(self.controller.status()['phase'], 'activating')
        self.assertEqual(self.controller.status()['password'], '')
        self.assertEqual(self.manager.deactivations, [])

    def test_restart_recovers_active_hotspot_without_rotating_password(self):
        self.activate()
        password = self.controller.status()['password']
        restarted = recovery.Recovery(self.manager, self.root, self.keyfile, 'test-machine', lambda: self.now)
        restarted.tick()
        self.assertEqual(restarted.status()['password'], password)
        self.assertEqual(self.manager.activations, 1)

    def test_prg_retries_previous_uuid_and_new_hotspot_uses_new_password(self):
        self.activate()
        first = self.controller.status()['password']
        self.assertTrue(self.controller.request_retry())
        self.now = 310
        self.controller.tick()
        self.assertEqual(self.manager.retries, [self.manager.previous])
        self.assertFalse(self.keyfile.exists())
        self.assertEqual(self.controller.status()['password'], '')
        self.now = 609
        self.controller.tick()
        self.assertEqual(self.manager.activations, 1)
        self.now = 610
        self.controller.tick()
        self.assertEqual(self.manager.activations, 2)
        self.assertNotEqual(self.controller.status()['password'], first)

    def test_prg_is_not_accepted_outside_hotspot(self):
        self.assertFalse(self.controller.request_retry())
        self.assertEqual(self.manager.retries, [])

    def test_wifi_recovery_removes_ap_key_and_returns_normal_state(self):
        self.activate()
        self.manager.observation = dict(uuid=self.manager.previous, mode='infrastructure', connected=True, ip='192.168.1.2')
        self.controller.tick()
        self.assertEqual(self.controller.status()['phase'], 'connected')
        self.assertEqual(self.controller.status()['password'], '')
        self.assertFalse(self.keyfile.exists())

    def test_foreign_access_point_is_not_replaced(self):
        self.manager.observation = dict(uuid='22222222-2222-4222-8222-222222222222', mode='ap', connected=True, ip='10.42.0.1')
        self.activate()
        self.assertEqual(self.manager.activations, 0)
        self.assertEqual(self.controller.status()['phase'], 'unmanaged')

    def test_failure_to_activate_does_not_expose_unconfirmed_key(self):
        self.manager.fail_activation = True
        self.activate()
        self.assertEqual(self.controller.status()['password'], '')
        self.assertEqual(self.controller.status()['phase'], 'waiting')

    def test_keyfile_is_private_and_state_contains_no_password(self):
        self.activate()
        self.assertEqual(self.keyfile.stat().st_mode & 0o777, 0o600)
        password = self.controller.status()['password']
        self.assertNotIn(password, self.controller.state_path.read_text())
        config = self.keyfile.read_text()
        self.assertIn('proto=rsn;', config)
        self.assertIn('pairwise=ccmp;', config)

    def test_journal_messages_never_include_password(self):
        with self.assertLogs(recovery.LOG, level='INFO') as logs:
            self.activate()
        password = self.controller.status()['password']
        self.assertNotIn(password, '\n'.join(logs.output))

    def test_nmcli_arguments_never_contain_password(self):
        self.activate()
        runner = Mock(return_value=SimpleNamespace(returncode=0, stdout='', stderr=''))
        manager = recovery.NetworkManager('wlan0', runner)
        manager.activate(self.keyfile, self.controller.ap_uuid)
        password = self.controller.status()['password']
        self.assertTrue(runner.called)
        for call in runner.call_args_list:
            self.assertNotIn(password, repr(call))
            self.assertEqual(call.kwargs['env']['LC_ALL'], 'C')

    def test_nmcli_error_output_is_not_propagated(self):
        password = recovery.generate_password()
        runner = Mock(return_value=SimpleNamespace(returncode=1, stdout=password, stderr=password))
        with self.assertRaises(recovery.NetworkFailure) as error:
            recovery.NetworkManager('wlan0', runner).command(['device', 'status'])
        self.assertNotIn(password, str(error.exception))

    def test_automatic_disconnect_keeps_profile_while_manual_disconnect_removes_it(self):
        runner = Mock(return_value=SimpleNamespace(returncode=0, stdout='', stderr=''))
        manager = recovery.NetworkManager('wlan0', runner)
        manager.deactivate(self.manager.previous, preserve_profile=True)
        self.assertEqual(len(runner.call_args_list), 1)
        self.assertIn('down', runner.call_args.args[0])
        manager.deactivate(self.manager.previous)
        self.assertIn('delete', runner.call_args.args[0])

    def test_iw_counts_associations_and_rejects_failed_or_unrecognizable_output(self):
        runner = Mock(return_value=SimpleNamespace(returncode=0, stdout='', stderr=''))
        manager = recovery.NetworkManager('wlan0', runner)
        self.assertEqual(manager.client_count(), 0)
        runner.return_value.stdout = 'Station 02:00:00:00:00:01 (on wlan0)\n\tinactive time: 20 ms\nStation 02:00:00:00:00:02 (on wlan0)\n'
        self.assertEqual(manager.client_count(), 2)
        self.assertEqual(runner.call_args.args[0], ['iw', 'dev', 'wlan0', 'station', 'dump'])
        self.assertEqual(runner.call_args.kwargs['timeout'], 5)
        for result in (SimpleNamespace(returncode=1, stdout='', stderr='private-fixture'),
                       SimpleNamespace(returncode=0, stdout='unknown output', stderr='')):
            runner.return_value = result
            with self.assertRaises(recovery.NetworkFailure):
                manager.client_count()
        runner.side_effect = subprocess.TimeoutExpired('iw', 5)
        with self.assertRaises(recovery.NetworkFailure):
            manager.client_count()

    def test_pending_configuration_is_conservative_and_can_cover_other_interfaces(self):
        path = self.root / 'network-change.json'
        self.assertFalse(recovery.network_change_pending(path=path))
        with patch.object(recovery.time, 'clock_gettime', return_value=100):
            for state, deadline, expected in (('prepared', 120, True), ('applying', 120, True),
                                              ('prepared', 99, False), ('unconfirmed', 99, True),
                                              ('confirmed', 120, False), ('rolled_back', 120, False)):
                path.write_text(json.dumps(dict(interface='eth0', state=state, deadline=deadline)))
                with self.subTest(state=state, deadline=deadline):
                    self.assertEqual(recovery.network_change_pending(path=path), expected)
                    self.assertFalse(recovery.network_change_pending('wlan0', path))
            for value in ('{', '[]', '{"interface":"wlan0","state":"unexpected"}',
                          '{"interface":"wlan0","state":"applying","deadline":true}'):
                path.write_text(value)
                self.assertTrue(recovery.network_change_pending(path=path))
        with patch.object(Path, 'read_text', side_effect=PermissionError(13, 'private-fixture')):
            self.assertTrue(recovery.network_change_pending(path=path))

    def test_control_errors_are_typed_throttled_and_recovery_is_logged_without_payload(self):
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.connect.side_effect = PermissionError(13, 'private-fixture')
        with patch.object(client.socket, 'socket', return_value=connection), patch.object(client.time, 'monotonic', return_value=10):
            with self.assertLogs(client.LOG, level='INFO') as logs:
                self.assertIsNone(client.request('status'))
                self.assertIsNone(client.request('status'))
                connection.connect.side_effect = None
                connection.recv.return_value = b'{"phase":"hotspot","password":"private-fixture"}\n'
                self.assertEqual(client.request('status')['phase'], 'hotspot')
        self.assertEqual(len(logs.output), 2)
        self.assertIn('reason=permission_denied errno=13', logs.output[0])
        self.assertIn('control_recovered operation=status', logs.output[1])
        self.assertNotIn('private-fixture', '\n'.join(logs.output))

    def test_control_invalid_response_and_timeout_are_safe_failures(self):
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        with patch.object(client.socket, 'socket', return_value=connection):
            for response in (b'private-fixture', b'[]', b'{"phase":{}}', b'{"phase":"unknown"}'):
                client._failures.clear()
                connection.recv.return_value = response
                with self.assertLogs(client.LOG, level='WARNING') as logs:
                    self.assertIsNone(client.request('status'))
                self.assertIn('reason=invalid_response', logs.output[0])
                self.assertNotIn('private-fixture', logs.output[0])
            client._failures.clear()
            connection.connect.side_effect = TimeoutError('private-fixture')
            with self.assertLogs(client.LOG, level='WARNING') as logs:
                self.assertIsNone(client.request('status'))
            self.assertIn('reason=timeout', logs.output[0])

    def test_nm_observation_requires_association_and_usable_ip(self):
        runner = Mock(side_effect=[SimpleNamespace(returncode=0, stdout='GENERAL.STATE:100 (connected)\nGENERAL.CON-UUID:'+self.manager.previous+'\nIP4.ADDRESS[1]:169.254.1.1/16', stderr=''), SimpleNamespace(returncode=0, stdout='infrastructure', stderr='')])
        observation = recovery.NetworkManager('wlan0', runner).observe()
        self.assertFalse(observation['connected'])

    def test_oled_line_validates_all_fields_and_uses_actual_ip(self):
        self.activate()
        line = client.hotspot_line(self.controller.status())
        self.assertTrue(line.startswith(b'WIFI_AP ML-'))
        self.assertIn(b'\thttps://10.42.0.1\t', line)
        self.assertEqual(line.count(b'\t'), 2)
        self.assertIsNone(client.hotspot_line(dict(self.controller.status(), ssid='bad\nTX 00')))
        self.assertIsNone(client.hotspot_line(dict(self.controller.status(), ip='not-an-ip')))
        self.assertIsNone(client.hotspot_line(dict(self.controller.status(), phase='waiting')))

    def test_client_refuses_arbitrary_commands(self):
        with self.assertRaises(ValueError):
            client.request('shell')
        self.assertIsNone(client.request('status', str(self.root/'absent.sock')))

    def test_socket_rejects_unapproved_uid(self):
        handler = recovery.ControlHandler.__new__(recovery.ControlHandler)
        handler.request = Mock()
        handler.request.getsockopt.return_value = struct.pack('3i', 1, 9999, 9999)
        handler.rfile, handler.wfile = io.BytesIO(b'status\n'), io.BytesIO()
        handler.server = SimpleNamespace(allowed_uid=1234, recovery=Mock())
        with patch.object(socket, 'SO_PEERCRED', 17, create=True):
            handler.handle()
        self.assertEqual(handler.wfile.getvalue(), b'')
        handler.server.recovery.status.assert_not_called()

    def test_socket_accepts_service_uid_but_has_no_arbitrary_operations(self):
        handler = recovery.ControlHandler.__new__(recovery.ControlHandler)
        handler.request = Mock()
        handler.request.getsockopt.return_value = struct.pack('3i', 1, 1234, 1)
        handler.rfile, handler.wfile = io.BytesIO(b'run anything\n'), io.BytesIO()
        handler.server = SimpleNamespace(allowed_uid=1234, recovery=self.controller)
        with patch.object(socket, 'SO_PEERCRED', 17, create=True):
            handler.handle()
        self.assertEqual(json.loads(handler.wfile.getvalue()), dict(error='invalid_command'))


    def oled_gateway(self, locale):
        import gateway_service
        import operational_events
        connection = sqlite3.connect(':memory:')
        self.addCleanup(connection.close)
        operational_events.initialize(connection)
        gateway = gateway_service.GatewayService()
        gateway.buf = SimpleNamespace(conn=connection)
        gateway.web_settings_path = self.root / 'web-settings.json'
        gateway.web_settings_path.write_text(json.dumps({'locale': locale}), encoding='utf-8')
        gateway.ser = Mock()
        gateway.ser.write.side_effect = len
        return gateway

    def test_gateway_oled_and_central_log_keep_password_separate(self):
        import gateway_service
        self.activate()
        status = self.controller.status()
        gateway = self.oled_gateway('gl')
        connection = gateway.buf.conn
        with patch.object(gateway_service.maintenance, 'display_request', return_value=None), \
             patch.object(client, 'request', return_value=status), self.assertLogs(gateway_service.LOG, level='INFO') as logs:
            gateway.push_oled()
            gateway.push_oled()
        self.assertEqual(len(logs.output), 1)
        self.assertIn('phase=hotspot result=sent', logs.output[0])
        self.assertNotIn(status['password'], logs.output[0])
        self.assertEqual(gateway.ser.write.call_args[0][0], b'OLED_LOCALE gl\n' + client.hotspot_line(status))
        events = connection.execute('SELECT data_json FROM operational_events').fetchall()
        self.assertEqual(len(events), 1)
        self.assertNotIn(status['password'], repr(events))
        self.assertNotIn(status['password'], repr(connection.execute('SELECT signature FROM operational_checkpoints').fetchall()))
        self.assertEqual(json.loads(events[0][0])['state'], 'hotspot')

    def test_gateway_oled_waits_for_confirmed_wifi_status_during_recovery(self):
        import gateway_service
        self.activate()
        hotspot = self.controller.status()
        gateway = self.oled_gateway('es')
        normal = b'OLED_ACCESS -\n'
        states = [hotspot, None, {'phase': 'hotspot'}, {'phase': 'reconnecting'}, None, {'phase': 'connected'}]
        with patch.object(gateway_service.maintenance, 'display_request', return_value=None), \
             patch.object(client, 'request', side_effect=states), \
             patch.object(gateway, '_oled_access', return_value=normal) as access, \
             self.assertLogs(gateway_service.LOG, level='INFO') as logs:
            for expected in [client.hotspot_line(hotspot), None, None, b'OLED_WIFI_CONNECTING\n', None]:
                gateway.ser.write.reset_mock()
                gateway.push_oled()
                if expected is None:
                    gateway.ser.write.assert_not_called()
                else:
                    gateway.ser.write.assert_called_once_with(b'OLED_LOCALE es\n' + expected)
            access.assert_not_called()
            gateway.push_oled()
            access.assert_called_once_with()
            gateway.ser.write.assert_called_once_with(b'OLED_LOCALE es\n' + normal)
        self.assertIn('result=deferred', repr(logs.output))
        self.assertNotIn(hotspot['password'], repr(logs.output))

    def test_gateway_oled_only_shows_wifi_connecting_during_real_recovery(self):
        import gateway_service
        gateway = self.oled_gateway('eu')
        with patch.object(gateway_service.maintenance, 'display_request', return_value=None), \
             patch.object(client, 'request', side_effect=[{'phase': 'reconnecting'}, {'phase': 'waiting'}, None]), \
             patch.object(gateway, '_lan_ips', return_value='') as lan_ip:
            gateway.push_oled()
            gateway.ser.write.assert_called_once_with(b'OLED_LOCALE eu\nOLED_WIFI_CONNECTING\n')
            lan_ip.assert_not_called()
            for _ in range(2):
                gateway.push_oled()
                update = gateway.ser.write.call_args.args[0]
                self.assertEqual(update, b'OLED_LOCALE eu\nOLED_ACCESS -\n')

    def test_prg_dispatches_only_fixed_retry_command(self):
        import gateway_service
        gateway = gateway_service.GatewayService.__new__(gateway_service.GatewayService)
        with patch.object(client, 'request', return_value=dict(accepted=True)) as request:
            gateway.handle_rx_line('[wifi] retry')
        request.assert_called_once_with('retry')


if __name__ == '__main__':
    unittest.main()
