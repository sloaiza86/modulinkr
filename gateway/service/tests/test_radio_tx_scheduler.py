"""Comprueba la disponibilidad del USB y la prioridad de respuestas LoRa."""
import os
import secrets
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gateway_service as gateway
import protocol


class RadioTxSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.service = gateway.GatewayService()
        self.service.ser = Mock()
        self.service.ser.write.side_effect = len
        self.service.sec_key = None
        self.service.sf, self.service.bw_khz = 12, 125
        self.service._radio_profile = self.service._desired_radio_profile()
        self.service._radio_rx_ready = True
        self.service.buf = Mock()
        self.service._gw_epoch = lambda: 0
        self.service._gw_sec_ts = lambda: 0
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.startup_config = Path(directory.name) / 'serial_startup.json'
        config = patch.object(gateway, "SERIAL_STARTUP_CONFIG", self.startup_config)
        config.start()
        self.addCleanup(config.stop)
        self.now = 100.0
        clock = patch.object(gateway.time, "monotonic", side_effect=lambda: self.now)
        metrics = patch.object(gateway.gateway_metrics, "record")
        self.addCleanup(clock.stop)
        self.addCleanup(metrics.stop)
        clock.start()
        self.record = metrics.start()

    def serial_commands(self, prefix):
        lines = [call.args[0].decode().split() for call in self.service.ser.write.call_args_list]
        return [tokens for tokens in lines if tokens[0] == prefix]

    def serial_frames(self):
        return [bytes.fromhex(payload) for _, _, payload in self.serial_commands('TX')]

    def tx_report(self, *, operation_id=None, length=None, tx=0, rx=0, total=1):
        _, current_id, payload = self.serial_commands('TX')[-1]
        self.assertRegex(current_id, r'^[0-9a-f]{16}$')
        if length is None:
            length = len(bytes.fromhex(payload))
        self.service.handle_rx_line(
            f'[tx] id={operation_id or current_id} len={length} tx={tx} rx={rx} total={total}')

    def profile_report(self, *, operation_id=None, sf=None, status=0, rx=0, valid=1, power=None, band=None):
        _, current_id, net_id, freq, current_sf, bw, current_power, current_band = self.serial_commands('RADIO')[-1]
        self.assertRegex(current_id, r'^[0-9a-f]{16}$')
        self.service.handle_rx_line(
            f'[radio] id={operation_id or current_id} net_id={net_id} freq_hz={freq} '
            f'sf={sf or current_sf} bw_khz={bw} status={status} rx={rx} valid={valid} '
            f'tx_dbm={current_power if power is None else power} band={band or current_band}')

    def start_gateway(self, **variables):
        with patch.dict(os.environ, variables, clear=True):
            self.service = gateway.GatewayService()
        self.service.ser = Mock()
        self.service.ser.write.side_effect = len
        return self.service

    def test_setup_detects_usb_firmware_but_never_configures_an_unconfirmed_radio(self):
        root = self.startup_config.parent
        identity = root / 'identity.json'
        setup = dict(MODULINKR_SETUP_ORIGIN='https://192.0.2.1', MODULINKR_IDENTITY_CONFIG=str(identity))
        with sqlite3.connect(':memory:') as connection:
            self.addCleanup(connection.close)
            connection.execute('CREATE TABLE radio_identity(id INTEGER PRIMARY KEY, version TEXT, port TEXT, ts REAL)')
            for variables in (setup, dict(setup, MODULINKR_LORA_BAND='UNCONFIRMED'),
                              dict(setup, MODULINKR_LORA_BAND='HF'),
                              dict(MODULINKR_LORA_BAND='UNCONFIRMED')):
                with self.subTest(variables=variables):
                    service = self.start_gateway(**variables)
                    service.buf = Mock(conn=connection)
                    service.push_radio()
                    service.handle_rx_line('[fw] version=1.0.0')
                    self.assertEqual(connection.execute('SELECT version FROM radio_identity').fetchone(), ('1.0.0',))
                    service.handle_rx_line('[radio-rx] status=0')
                    self.assertFalse(service.radio_link_ready())
                    self.assertFalse(service.send_beacon())
                    self.assertFalse(self.serial_commands('RADIO'))
                    self.assertFalse(self.serial_frames())
            identity.touch()
            service = self.start_gateway(**setup)
            service.push_radio()
            self.assertEqual(self.serial_commands('RADIO')[0][-2:], ['10', 'HF'])

    def test_container_requires_the_persisted_hardware_profile_and_reports_only_an_exact_ack(self):
        radio = gateway.backup_radio_profile
        root = self.startup_config.parent
        database = root / 'container.db'
        connection = sqlite3.connect(database)
        self.addCleanup(connection.close)
        uid = '010203040506'
        variables = dict(MODULINKR_INSTALLATION_PLATFORM='container', MODULINKR_DB=str(database),
                         MODULINKR_IDENTITY_CONFIG=str(root / 'identity.json'))

        def boot():
            service = self.start_gateway(**variables)
            service.identity = Mock(uid=uid)
            service.buf = Mock(conn=connection)
            service.push_radio()
            self.assertFalse(self.serial_commands('RADIO'))
            return service

        def save(profile, device=uid):
            generation = secrets.token_hex(16)
            radio._write_json(radio._runtime_path(database), dict(generation=generation, profile=profile,
                                                                  key='', device_uid=device))
            return generation

        service = boot()
        service._portable_radio_tick(1)
        service.push_radio()
        self.assertFalse(self.serial_commands('RADIO'))
        self.assertFalse(radio._runtime_entry(database, True)[0]['ready'])
        self.assertEqual(radio._current_profile(database, 'compose', uid).values, radio.DEFAULTS)
        save(radio.DEFAULTS)
        service._portable_radio_tick(2)
        service.push_radio()
        self.assertFalse(self.serial_commands('RADIO'))
        values = dict(radio.DEFAULTS, region='CN470', network_id=12, frequency_hz=470300000,
                      band='LF', tx_power_dbm=22)
        save(values, '010203040507')
        service._portable_radio_tick(3)
        service.push_radio()
        self.assertFalse(self.serial_commands('RADIO'))
        generation = save(values)
        for step in (4, 6):
            if step == 6:
                service = boot()
            service._portable_radio_tick(step)
            service.push_radio()
            self.assertEqual(self.serial_commands('RADIO')[0][2:], ['12', '470300000', '7', '125', '22', 'LF'])
            record, profile = radio._runtime_entry(database, True)
            self.assertEqual(profile.values, values)
            self.assertEqual(record['generation'], generation)
            self.assertFalse(record['ready'])
            self.profile_report()
            service._portable_radio_tick(step + 1)
            self.assertTrue(radio._runtime_entry(database, True)[0]['ready'])
        save(dict(values, band='HF'))
        with self.assertLogs(gateway.LOG, 'WARNING') as logs:
            for step in (8, 9):
                service._portable_radio_tick(step)
                service.push_radio()
        self.assertEqual(len(logs.records), 1)
        self.assertFalse(service.radio_tx_ready())
        self.assertFalse(radio._runtime_entry(database, True)[0]['ready'])
        self.assertEqual(len(self.serial_commands('RADIO')), 1)
        save(values)
        service._portable_radio_tick(10)
        service.push_radio()
        self.assertFalse(service.radio_tx_ready())
        self.assertEqual(len(self.serial_commands('RADIO')), 2)
        self.profile_report()
        self.assertTrue(service.radio_tx_ready())

    def test_commission_can_read_the_container_before_any_transmission_and_waits_for_the_receiver(self):
        radio = gateway.backup_radio_profile
        root = self.startup_config.parent
        database = root / 'empty.db'
        uid = '010203040506'
        variables = dict(MODULINKR_INSTALLATION_PLATFORM='container', MODULINKR_DB=str(database),
                         MODULINKR_IDENTITY_CONFIG=str(root / 'identity.json'))
        service = self.start_gateway(**variables)
        connection = sqlite3.connect(database)
        self.addCleanup(connection.close)
        service.buf = Mock(conn=connection)
        service.identity = Mock(uid=uid)
        service._portable_radio_tick(self.now)
        service.push_radio()
        self.assertFalse(self.serial_commands('RADIO'))

        def advance(_seconds):
            self.now += 1
            service._portable_radio_tick(self.now)
            service.push_radio()
            if self.now == 101:
                self.assertEqual(self.serial_commands('RADIO')[0][-2:], ['12', 'HF'])
                self.profile_report()

        with patch.dict(os.environ, variables), patch.object(radio.time, 'sleep', side_effect=advance):
            result = radio.commission_radio(dict(band='HF', tx_power_dbm=12), database=database,
                                            device_uid=uid, timeout=5)
        self.assertEqual(self.now, 102)
        self.assertEqual(result.values, dict(radio.DEFAULTS, band='HF', tx_power_dbm=12))
        self.assertTrue(service.radio_link_ready())

    def test_only_the_complete_current_profile_can_enable_transmission(self):
        service = self.start_gateway(MODULINKR_LORA_BAND='HF', MODULINKR_TX_POWER_DBM='14')
        service.push_radio()
        command = self.serial_commands('RADIO')[0]
        self.assertEqual(command[2:], ['1', '869525000', '7', '125', '14', 'HF'])
        prefix = (f'[radio] id={command[1]} net_id=1 freq_hz=869525000 sf=7 bw_khz=125 '
                  'status=0 rx=0 valid=1')
        with self.assertLogs(gateway.LOG, 'WARNING') as logs:
            for suffix in ('', ' tx_dbm=14', ' band=HF', ' tx_dbm=14 band=hf', ' tx_dbm=14 band=HF trailing'):
                service.handle_rx_line(prefix + suffix)
                self.assertFalse(service.radio_tx_ready())
        self.assertEqual(len(logs.records), 1)
        self.assertIn('event=radio.profile_reply_invalid', logs.output[0])
        self.profile_report()
        self.assertTrue(service.radio_tx_ready())
        self.assertEqual(len(self.serial_commands('RADIO')), 1)

    def test_unsupported_power_or_band_blocks_the_profile_and_migrations(self):
        for variables in (dict(MODULINKR_LORA_BAND='LF'), dict(MODULINKR_LORA_BAND='unknown'),
                          dict(MODULINKR_TX_POWER_DBM='23'), dict(MODULINKR_TX_POWER_DBM='1'),
                          dict(MODULINKR_TX_POWER_DBM='invalid')):
            with self.subTest(variables=variables):
                service = self.start_gateway(**variables)
                service.push_radio()
                self.assertFalse(self.serial_commands('RADIO'))
                self.assertFalse(service.radio_tx_ready())
        service = self.start_gateway(MODULINKR_LORA_BAND='HF', MODULINKR_TX_POWER_DBM='10')
        service.push_radio()
        self.profile_report()
        self.assertTrue(service.radio_tx_ready())
        profile = service.radio_profile()
        service._apply_profile(dict(profile, freq_hz=470300000))
        self.assertEqual(len(self.serial_commands('RADIO')), 1)
        self.assertFalse(service.radio_tx_ready())
        service._apply_profile(profile)
        self.assertFalse(service.radio_tx_ready())
        self.profile_report()
        self.assertTrue(service.radio_tx_ready())

    def test_late_profile_reply_never_unlocks_an_expired_request(self):
        service = self.start_gateway(MODULINKR_LORA_BAND='LF', MODULINKR_LORA_REGION='CN470',
                                     MODULINKR_LORA_FREQ_HZ='470300000', MODULINKR_TX_POWER_DBM='2')
        service.push_radio()
        self.assertEqual(self.serial_commands('RADIO')[0][-2:], ['2', 'LF'])
        self.now = service._pending_radio_profile[2]
        self.profile_report()
        self.assertFalse(service.radio_tx_ready())
        service.push_radio()
        self.profile_report()
        self.assertTrue(service.radio_tx_ready())

    def test_lost_profile_logs_one_warning_until_the_receiver_confirms_recovery(self):
        service = self.service
        self.assertTrue(service.radio_link_ready())
        service._apply_profile(dict(service.radio_profile(), sf=8))
        with self.assertLogs(gateway.LOG, 'WARNING') as logs:
            for _ in range(3):
                self.profile_report(power=12)
                self.now += gateway.RADIO_PROFILE_REPLY_S
                service.push_radio()
                self.assertFalse(service.radio_link_ready())
        self.assertEqual(len(logs.records), 1)
        self.assertIn('event=radio.profile_unconfirmed', logs.output[0])
        self.profile_report()
        self.assertTrue(service.radio_link_ready())
        service._apply_profile(dict(service.radio_profile(), sf=9))
        with self.assertLogs(gateway.LOG, 'WARNING'):
            self.profile_report(power=12)

    def test_long_frame_keeps_the_usb_free_and_ack_passes_a_waiting_welcome(self):
        service = self.service
        data = protocol.build_fw_bcast_data(1, 0, bytes(160), 1, 1, 1)
        self.assertGreater(protocol.toa_ms(len(data), 12, 125), 1000)
        with patch.object(gateway.time, 'sleep', side_effect=AssertionError('blocking radio wait')):
            self.assertTrue(service._tx(data))
            earliest = service._radio_completion.earliest
            self.now += 1.01
            service.send_welcome(2, 2, protocol.ACK_OK)
            service.send_ack(1, 1, 21, protocol.ACK_OK)
            self.assertFalse(service.send_beacon())
            service._flush_radio_replies()
            self.assertEqual(self.serial_frames(), [data])
            self.assertEqual((service.n_ack, service.n_welcome), (0, 0))
            self.assertEqual(self.record.call_count, 1)
            self.now = earliest - gateway.TX_RECEIVE_GUARD_S
            self.tx_report(length=len(data) + 1, total=8)
            self.assertGreater(service.radio_tx_available_at, earliest)
            self.tx_report(total=9)
            self.assertAlmostEqual(service.radio_tx_available_at, earliest)
            self.now = earliest + .001
            self.assertFalse(service.send_beacon())
            service._flush_radio_replies()
            self.assertEqual(self.serial_frames()[-1][protocol.OFF_FRAME_TYPE], protocol.FRAME_ACK)
            self.assertEqual(service.n_ack, 0)
            self.tx_report(total=10)
            self.assertEqual(service.n_ack, 1)
            self.now = service.radio_tx_available_at + .001
            service._flush_radio_replies()
            self.assertEqual(self.serial_frames()[-1][protocol.OFF_FRAME_TYPE], protocol.FRAME_WELCOME)
            self.assertEqual(service.n_welcome, 0)
            self.tx_report(total=11)
            self.assertEqual(service.n_welcome, 1)

    def test_missing_local_confirmation_waits_for_the_fallback_deadline(self):
        service = self.service
        self.assertTrue(service.send_beacon())
        deadline = service.radio_tx_available_at
        self.now = deadline - .001
        self.assertFalse(service.send_beacon())
        self.now = deadline + .001
        with self.assertLogs(gateway.LOG, level='WARNING') as logs:
            self.assertTrue(service.send_beacon())
        self.assertIn('event=radio.tx_completion_timeout', logs.output[0])
        self.assertEqual(len(self.serial_frames()), 2)
        first, second = self.serial_commands('TX')
        self.assertNotEqual(first[1], second[1])

    def test_late_same_length_confirmation_cannot_complete_a_different_ack(self):
        service = self.service
        service.send_ack(1, 1, 10, protocol.ACK_OK)
        service._flush_radio_replies()
        _, previous_id, previous_payload = self.serial_commands('TX')[-1]
        self.now = service.radio_tx_available_at + .001
        service._flush_radio_replies()
        self.assertEqual(len(self.serial_frames()), 1)
        self.assertEqual(service.n_ack, 0)
        service.send_ack(1, 1, 11, protocol.ACK_OK)
        service._flush_radio_replies()
        _, current_id, current_payload = self.serial_commands('TX')[-1]
        self.assertNotEqual(previous_id, current_id)
        self.assertEqual(len(previous_payload), len(current_payload))
        deadline = service.radio_tx_available_at
        self.tx_report(operation_id=previous_id, rx=-6, total=80)
        self.assertEqual(service._radio_completion.operation_id, current_id)
        self.assertEqual(service.radio_tx_available_at, deadline)
        self.assertTrue(service.radio_link_ready())
        self.assertEqual((service.n_ack, service.radio_reported_tx_total), (0, 0))
        self.tx_report(total=81)
        self.tx_report(rx=-6, total=82)
        self.assertEqual((service.n_ack, service.radio_reported_tx_total), (1, 81))
        self.assertTrue(service.radio_link_ready())

    def test_emitted_welcome_with_failed_receive_preserves_the_next_ack_until_rx_recovers(self):
        service = self.service
        service.send_welcome(1, 1, protocol.ACK_OK)
        service._flush_radio_replies()
        service.send_ack(2, 2, 50, protocol.ACK_OK)
        self.tx_report(rx=-6)
        self.assertEqual(service.n_welcome, 1)
        self.now = service.radio_tx_available_at + .001
        service._flush_radio_replies()
        self.assertFalse(service.send_beacon())
        self.assertEqual(len(self.serial_frames()), 1)
        self.assertEqual(len(service._radio_acks), 1)
        service.handle_rx_line('[radio-rx] status=0')
        service._flush_radio_replies()
        self.assertEqual([frame[protocol.OFF_FRAME_TYPE] for frame in self.serial_frames()],
                         [protocol.FRAME_WELCOME, protocol.FRAME_ACK])
        self.assertEqual(service.n_ack, 0)
        self.tx_report(total=2)
        self.assertEqual(service.n_ack, 1)

    def test_malformed_tx_and_receive_status_cannot_release_the_airtime_guard(self):
        service = self.service
        service.send_ack(1, 1, 10, protocol.ACK_OK)
        service._flush_radio_replies()
        pending = service._radio_completion
        prefix = f'[tx] id={pending.operation_id} len={pending.length}'
        deadline = service.radio_tx_available_at
        for line in ('[radio-rx] status=-32769', prefix,
                     f'{prefix} tx=0 rx=-32769 total=1',
                     f'{prefix} tx=0 rx=-6 total=4294967296',
                     f'{prefix} tx=0 rx=0 total=1 trailing'):
            with self.subTest(line=line):
                service.handle_rx_line(line)
                self.assertIs(service._radio_completion, pending)
                self.assertEqual(service.radio_tx_available_at, deadline)
                self.assertTrue(service.radio_link_ready())
                self.assertEqual(service.n_ack, 0)
        self.tx_report()
        self.assertEqual(service.n_ack, 1)

    def test_profile_retry_ignores_old_id_wrong_parameters_and_failed_application(self):
        service = self.service
        service._reset_radio_link()
        with patch.object(gateway.time, 'sleep', side_effect=AssertionError('blocking profile wait')):
            service.push_radio()
            first_id = self.serial_commands('RADIO')[-1][1]
            self.assertEqual(service._pending_radio_profile[2] - self.now, 25)
            self.now += 24.999
            service.push_radio()
            self.assertEqual(len(self.serial_commands('RADIO')), 1)
            self.now += .002
            service.push_radio()
            self.assertNotEqual(self.serial_commands('RADIO')[-1][1], first_id)
            self.assertAlmostEqual(service._pending_radio_profile[2] - self.now, gateway.RADIO_PROFILE_REPLY_S)
            self.profile_report(operation_id=first_id)
            self.assertFalse(service.radio_link_ready())
            for fields in (dict(sf=7), dict(status=-2), dict(valid=0), dict(power=11), dict(band='LF'),
                           dict(power=0, band='NONE', valid=0)):
                with self.subTest(fields=fields):
                    self.profile_report(**fields)
                    self.assertFalse(self.serial_commands('STARTUP'))
                    service.handle_rx_line('[radio-rx] status=0')
                    self.assertIsNone(service._radio_profile)
                    self.assertFalse(service.radio_tx_ready())
                    attempts = len(self.serial_commands('RADIO'))
                    service.push_radio()
                    self.assertEqual(len(self.serial_commands('RADIO')), attempts)
                    self.now += gateway.RADIO_PROFILE_REPLY_S
                    service.push_radio()
                    self.assertEqual(len(self.serial_commands('RADIO')), attempts + 1)
            self.profile_report()
            self.assertTrue(service.radio_tx_ready())
            attempts = len(self.serial_commands('RADIO'))
            service.push_radio()
            self.assertEqual(len(self.serial_commands('RADIO')), attempts)

    def test_serial_startup_config_requires_an_integer_from_zero_to_twenty(self):
        self.assertEqual(gateway.load_serial_startup_delay(), 5)
        for seconds in (0, 5, 13, 20):
            self.startup_config.write_text(f'{{"serial_startup_delay_s":{seconds}}}')
            self.assertEqual(gateway.load_serial_startup_delay(), seconds)
        for content in ('[]', 'null', '{}', 'private-content', '{"serial_startup_delay_s":"private-content"}',
                        '{"serial_startup_delay_s":true}', '{"serial_startup_delay_s":5.0}',
                        '{"serial_startup_delay_s":-1}', '{"serial_startup_delay_s":21}'):
            with self.subTest(content=content), self.assertLogs(gateway.LOG, 'WARNING') as logs:
                self.startup_config.write_text(content)
                self.assertEqual(gateway.load_serial_startup_delay(), 5)
            self.assertIn('event=radio.startup_config_invalid', logs.output[0])
            self.assertNotIn('private-content', logs.output[0])

    def test_startup_follows_first_confirmed_profile_once_per_open_port(self):
        service = self.service
        self.startup_config.write_text('{"serial_startup_delay_s":20}')
        service._reset_radio_link()
        service.push_radio()
        service.buf = None
        self.now += 21
        service.handle_rx_line('ModuLinkr/gateway-radio v1.0')
        service.push_radio()
        self.assertEqual(len(self.serial_commands('RADIO')), 1)
        self.assertFalse(self.serial_commands('STARTUP'))
        self.profile_report()
        self.assertTrue(service.radio_tx_ready())
        _, operation_id, delay = self.serial_commands('STARTUP')[0]
        self.assertRegex(operation_id, r'^[0-9a-f]{16}$')
        self.assertEqual(delay, '20')
        for reply in (f'id={operation_id} status=0 delay_s=21', f'id={operation_id} status=-32769 delay_s=20',
                      'id=unknown status=0 delay_s=20', f'id={operation_id} status=0 delay_s=20 trailing',
                      f'id={self.serial_commands("RADIO")[0][1]} status=0 delay_s=20'):
            service.handle_rx_line('[startup] ' + reply)
            self.assertIsNotNone(service._serial_startup.deadline)
        self.now += 8
        with self.assertLogs(gateway.LOG, 'INFO') as logs:
            service.handle_rx_line(f'[startup] id={operation_id} status=0 delay_s=20')
        self.assertIn('event=radio.startup_delay_confirmed', logs.output[0])
        self.assertIsNone(service._serial_startup.deadline)
        service.handle_rx_line('ModuLinkr/gateway-radio v1.0')
        service.push_radio()
        self.assertAlmostEqual(service._pending_radio_profile[2] - self.now, gateway.RADIO_PROFILE_REPLY_S)
        self.profile_report()
        self.assertEqual(len(self.serial_commands('STARTUP')), 1)

        old_id = operation_id
        service.buf = Mock()
        port = Mock()
        port.write.side_effect = len
        self.startup_config.write_text('{"serial_startup_delay_s":0}')
        with patch.object(gateway.serial, 'Serial', return_value=port):
            self.assertTrue(service._open_serial())
        service._reset_radio_link()
        service.push_radio()
        self.assertEqual(service._pending_radio_profile[2] - self.now, 25)
        self.profile_report()
        _, operation_id, delay = self.serial_commands('STARTUP')[0]
        self.assertNotEqual(operation_id, old_id)
        self.assertEqual(delay, '0')
        service.handle_rx_line(f'[startup] id={old_id} status=0 delay_s=20')
        self.assertIsNotNone(service._serial_startup.deadline)

    def test_startup_mismatch_or_rejection_leaves_radio_available_without_retry(self):
        for status, actual in ((0, 4), (-1, 5)):
            with self.subTest(status=status, actual=actual):
                service = self.service
                service._serial_startup = gateway.SerialStartup()
                service.ser.write.reset_mock()
                service._reset_radio_link()
                service.push_radio()
                self.profile_report()
                _, operation_id, delay = self.serial_commands('STARTUP')[0]
                self.assertEqual(delay, '5')
                with self.assertLogs(gateway.LOG, 'WARNING') as logs:
                    service.handle_rx_line(f'[startup] id={operation_id} status={status} delay_s={actual}')
                self.assertIn('event=radio.startup_delay_unconfirmed', logs.output[0])
                self.assertIsNone(service._serial_startup.deadline)
                service._reset_radio_link()
                service.push_radio()
                self.profile_report()
                self.assertTrue(service.radio_tx_ready())
                self.assertEqual(len(self.serial_commands('STARTUP')), 1)

    def test_missing_startup_ack_expires_without_blocking_radio_or_retrying(self):
        service = self.service
        service._reset_radio_link()
        service.push_radio()
        with patch.object(gateway.time, 'sleep', side_effect=AssertionError('blocking startup wait')):
            self.profile_report()
            _, operation_id, _ = self.serial_commands('STARTUP')[0]
            self.assertTrue(service.radio_tx_ready())
            self.assertAlmostEqual(service._serial_startup.deadline - self.now, gateway.RADIO_REPLY_TTL_S)
            self.now += gateway.RADIO_REPLY_TTL_S
            with self.assertLogs(gateway.LOG, 'WARNING') as logs:
                service.push_radio()
            self.assertIn('event=radio.startup_delay_timeout', logs.output[0])
            with self.assertLogs(gateway.LOG, 'INFO') as logs:
                service.handle_rx_line(f'[startup] id={operation_id} status=0 delay_s=5')
            self.assertIn('event=radio.startup_delay_confirmed', logs.output[0])
            with self.assertNoLogs(gateway.LOG, 'INFO'):
                service.handle_rx_line(f'[startup] id={operation_id} status=0 delay_s=5')
                service.push_radio()
            self.assertEqual(len(self.serial_commands('STARTUP')), 1)
            self.assertTrue(service.send_beacon())

    def test_exact_profile_with_receive_error_recovers_without_resending_profile(self):
        service = self.service
        service._reset_radio_link()
        service.push_radio()
        self.profile_report(rx=-6)
        self.assertEqual(service._radio_profile, service._desired_radio_profile())
        self.assertFalse(service.radio_tx_ready())
        service.handle_rx_line('[radio-rx] status=0')
        self.assertTrue(service.radio_tx_ready())
        service.push_radio()
        self.assertEqual(len(self.serial_commands('RADIO')), 1)

    def test_missing_boot_banner_recovers_profile_after_unavailable_tx_with_healthy_rx(self):
        service = self.service
        self.assertTrue(service.send_beacon())
        self.tx_report(tx=-30002, rx=0, total=0)
        self.assertFalse(service.radio_link_ready())
        self.assertEqual(service.radio_tx_errors, 1)
        self.now = service.radio_tx_available_at + .001
        service.push_radio()
        self.assertEqual(len(self.serial_commands('RADIO')), 1)
        self.assertEqual(len(self.serial_frames()), 1)
        self.profile_report()
        self.assertTrue(service.radio_tx_ready())
        service.push_radio()
        self.assertEqual(len(self.serial_commands('RADIO')), 1)

    def test_confirmed_config_waits_to_write_commit_before_changing_state(self):
        service = self.service
        service._config_hop = lambda origin: origin
        service.cfg_tx = dict(origin=1, chunks=[b'a'], xfer=22, push_id=8, pending={0},
                              phase='sending', total_len=1, sha=bytes(32), vence=150)
        service.radio_tx_available_at = 101.0
        service.config_on_ack({'cfg_xfer': 22, 'origin_id': 1, 'cfg_total': 1, 'cfg_mask': 1})
        service.config_tick(self.now)
        self.assertEqual(service.cfg_tx['phase'], 'sending')
        service.buf.config_push_state.assert_not_called()
        self.now = 101.1
        service.config_tick(self.now)
        self.assertEqual(service.cfg_tx['phase'], 'committing')
        service.buf.config_push_state.assert_called_once()
        self.assertEqual(self.serial_frames()[0][protocol.OFF_FRAME_TYPE], protocol.FRAME_CONFIG_COMMIT)

    def test_probe_timeout_distinguishes_queue_usb_and_confirmed_radio(self):
        service = self.service
        service.buf.hop_for.side_effect = lambda origin: origin
        service.buf.expire_probes.return_value = []
        service.buf.probe_next.return_value = dict(id=21, origin=1, para_que=1)
        service.probe_tick(self.now)
        self.tx_report()
        self.now = service.radio_tx_available_at + .6
        service.buf.probe_next.return_value = dict(id=22, origin=2, para_que=2)
        service.probe_tick(self.now)
        self.now += gateway.PROBE_TIMEOUT_S + .6
        service.buf.probe_next.return_value = None
        service.buf.expire_probes.return_value = [(21, 1, "asking"), (22, 2, "asking"), (23, 1, "pending")]
        with self.assertLogs(gateway.LOG, level="INFO") as logs:
            service.probe_tick(self.now)
        self.assertEqual([log.getMessage() for log in logs.records], [
            "event=node.poll_timeout probe_id=21 origin=1 phase=awaiting_response",
            "event=node.poll_timeout probe_id=22 origin=2 phase=tx_unconfirmed",
            "event=node.poll_timeout probe_id=23 origin=1 phase=queued",
        ])
        self.assertFalse(service._pending_probes)

    def test_profile_change_and_expiration_discard_queued_replies(self):
        service = self.service
        service.send_welcome(2, 2, protocol.ACK_OK)
        self.now += gateway.RADIO_REPLY_TTL_S
        service._flush_radio_replies()
        self.assertEqual(self.serial_frames(), [])
        service.send_ack(1, 1, 5, protocol.ACK_OK)
        service._apply_profile(dict(network_id=service.net_id, freq_hz=service.freq_hz,
                                    sf=7, bw_khz=125, max_ttl=4))
        self.assertFalse(service._radio_acks)
        self.assertFalse(service.radio_tx_ready())
        self.profile_report()
        self.assertTrue(service.radio_tx_ready())

    def test_retry_replaces_an_expired_ack_before_the_radio_can_flush(self):
        from test_physical_identity import uplink

        service = self.service
        service.net_id = 1
        service._radio_profile = service._desired_radio_profile()
        payload = uplink('101112131415')
        line = f'[rx] #1 len={len(payload)} rssi=-33.0 snr=12.0 hex={payload.hex()}'
        service.buf.accept.side_effect = [True, False, False]
        service._radio_rx_ready = False
        service.handle_rx_line(line)
        self.now += gateway.RADIO_REPLY_TTL_S - 1
        service.handle_rx_line(line)
        self.assertEqual(service.n_acksup, 1)
        self.now += 2
        with self.assertLogs(gateway.LOG, level='WARNING') as logs:
            service.handle_rx_line(line)
        self.assertIn('event=ack.queue_expired dest=1 ack_seq=7', logs.output[0])
        self.assertEqual(service.n_acksup, 1)
        service._radio_rx_ready = True
        service._flush_radio_replies()
        self.assertEqual(len(self.serial_frames()), 1)
        self.tx_report()
        self.assertEqual(service.n_ack, 1)

    def send_routed_welcome(self, hop=1):
        service = self.service
        service.send_welcome(2, hop, protocol.ACK_OK)
        service._flush_radio_replies()
        pending = service._radio_completion
        return pending.length, pending.earliest - gateway.TX_RECEIVE_GUARD_S

    def test_relay_welcome_protects_the_second_hop_against_the_recorded_beacon(self):
        service = self.service
        service.sec_key = secrets.token_bytes(16)
        service.identity = Mock(uid="aaaa000000ff", boot=4)
        service.identity.frame_destination.return_value = "aaaa00000002"
        service.identity.nonce.return_value = (4, 1)
        with patch.object(service, "_identity_operations_blocked"), patch("identity.blocked", return_value=""):
            length, end = self.send_routed_welcome()
            self.assertEqual(length, 63)
            self.now = end + .15
            self.tx_report(length=length + 1)
            self.assertIsNotNone(service._radio_completion)
            self.tx_report()
            end = self.now
            hop_s = (protocol.toa_ms(length, 12, 125) + 1049 + 250) / 1000
            self.assertAlmostEqual(hop_s, 4.093)
            self.now = end + 1.97
            seq = service.gw_seq
            self.assertFalse(service.send_beacon())
            self.assertEqual(service.gw_seq, seq)
            self.assertTrue(service._beacon_requested)
            self.assertTrue(service.radio_tx_ready())
            self.now = end + hop_s - .001
            self.assertFalse(service.send_beacon())
            self.now = end + hop_s + .001
            self.assertTrue(service.send_beacon())
            self.assertFalse(service._beacon_requested)

    def test_missing_confirmation_has_one_finite_window_from_the_serial_deadline(self):
        service = self.service
        length, _ = self.send_routed_welcome()
        deadline = service.radio_tx_available_at
        hop_s = (protocol.toa_ms(length, 12, 125) + 1049 + 250) / 1000
        self.now = deadline + .25
        with self.assertLogs(gateway.LOG, level="WARNING") as logs:
            self.assertFalse(service.send_beacon())
        self.assertIn("event=radio.tx_completion_timeout", logs.output[0])
        self.now = deadline + hop_s + .001
        self.assertTrue(service.send_beacon())

    def test_failed_welcome_direct_route_and_fast_profile_do_not_hold_beacons(self):
        service = self.service
        _, end = self.send_routed_welcome()
        self.now = end
        self.tx_report(tx=-1)
        self.assertEqual(service.n_welcome, 0)
        self.now = service.radio_tx_available_at + .001
        self.assertTrue(service.send_beacon())
        self.now = service.radio_tx_available_at + .001
        _, end = self.send_routed_welcome(hop=2)
        self.now = end
        self.tx_report()
        self.now = service.radio_tx_available_at + .001
        self.assertTrue(service.send_beacon())
        self.now = service.radio_tx_available_at + .001
        service.sf = 7
        service._radio_profile = service._desired_radio_profile()
        _, end = self.send_routed_welcome()
        self.now = end
        self.tx_report()
        self.now = service.radio_tx_available_at + .001
        self.assertTrue(service.send_beacon())

    def test_network_change_releases_the_previous_welcome_beacon_guard(self):
        service = self.service
        _, end = self.send_routed_welcome()
        self.now = end
        self.tx_report()
        self.now = service.radio_tx_available_at + .001
        self.assertFalse(service.send_beacon())
        profile = dict(network_id=2 if service.net_id == 1 else 1, freq_hz=service.freq_hz,
                       sf=service.sf, bw_khz=service.bw_khz, max_ttl=service.max_ttl)
        service._apply_profile(profile)
        self.assertFalse(service.send_beacon())
        self.profile_report()
        self.assertTrue(service.send_beacon())

    def test_ack_control_and_expired_latest_start_keep_their_turn(self):
        service = self.service
        _, end = self.send_routed_welcome()
        self.now = end
        self.tx_report()
        self.now = service.radio_tx_available_at + .001
        self.assertFalse(service.send_beacon())
        control = protocol.build_fw_bcast_poll(1, 1, 1, 1, 1, 4)
        self.assertFalse(service._tx(control, latest_start=self.now))
        service.send_ack(1, 1, 21, protocol.ACK_OK)
        self.assertFalse(service._tx(control))
        service._flush_radio_replies()
        self.assertEqual(self.serial_frames()[-1][protocol.OFF_FRAME_TYPE], protocol.FRAME_ACK)
        self.tx_report()
        self.now = service.radio_tx_available_at + .001
        self.assertTrue(service._tx(control, latest_start=self.now + .1))
