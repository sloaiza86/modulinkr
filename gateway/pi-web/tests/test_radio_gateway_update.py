"""Programación USB del Gateway con puerto, programador y servicios simulados."""
import importlib.util
import os
from pathlib import Path
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parent / 'pi-service'))
import configapi
import radioapi
import radio_firmware as firmware
import maintenanceapi

spec = importlib.util.spec_from_file_location('radio_service_tested', WEB.parent / 'pi-service/radio_service.py')
service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)


def image_bytes():
    image = bytearray(0x10200)
    image[0] = image[0x10000] = 0xE9
    struct.pack_into('<HBBII', image, 0x8000, 0x50AA, 1, 2, 0x9000, 0x5000)
    return bytes(image)


class ProgrammerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='radio update ')
        self.addCleanup(self.temp.cleanup)
        self.image = Path(self.temp.name) / 'image.bin'
        self.image.write_bytes(image_bytes())
        self.metadata = dict(version='0.0.91+010203040506', image_id=__import__('hashlib').sha256(self.image.read_bytes()).hexdigest(), size=self.image.stat().st_size)

    def run_update(self, error=None, recovery=False, versions=None):
        phases, actions = [], []
        with patch.object(firmware, 'image_metadata', return_value=self.metadata), patch.object(firmware, 'validate_port', return_value='/dev/ttyUSB0'), patch.object(firmware, 'read_version', side_effect=versions or ['0.0.90+000000000001',self.metadata['version']]) as version_probe, patch.object(firmware, 'service_action', side_effect=actions.append), patch.object(firmware, 'program', side_effect=error) as program:
            if error:
                with self.assertRaises(firmware.RadioUpdateError):
                    firmware.update(self.image, '/dev/serial/by-id/radio', self.metadata['version'], self.metadata['image_id'], recovery, phases.append)
            else:
                firmware.update(self.image, '/dev/serial/by-id/radio', self.metadata['version'], self.metadata['image_id'], recovery, phases.append)
        return phases, actions, program, version_probe

    def test_programs_gateway_usb_and_requires_version_after_boot(self):
        phases, actions, program, version_probe = self.run_update()
        self.assertEqual(actions, ['pause','resume'])
        self.assertEqual(phases, ['preparing','checking','writing','verifying','restoring','completed'])
        self.assertEqual(program.call_args.args[0], '/dev/ttyUSB0')
        self.assertEqual([call.args for call in version_probe.call_args_list],
                         [('/dev/ttyUSB0', 32), ('/dev/ttyUSB0', 32)])

    def test_setup_rejects_ambiguous_auto_selection_and_non_usb_devices(self):
        usb = types.SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=os.makedev(188, 0), st_ino=1, st_ctime_ns=1)
        with patch.dict(os.environ, {'MODULINKR_SETUP_PLATFORM': 'native', 'MODULINKR_SETUP_AUTO_PORT': '1'}), \
                patch.object(Path, 'resolve', lambda self: self), patch.object(Path, 'stat', return_value=usb), \
                patch.object(Path, 'glob', side_effect=[[Path('/dev/ttyUSB0')], [Path('/dev/ttyACM0')]]):
            with self.assertRaisesRegex(firmware.RadioUpdateError, 'setup_radio_ambiguous'):
                firmware.setup_device('/dev/ttyUSB0')
            os.environ['MODULINKR_SETUP_AUTO_PORT'] = '0'
            self.assertEqual(firmware.setup_device('/dev/ttyUSB0')[0], '/dev/ttyUSB0')
            os.environ['MODULINKR_SETUP_PLATFORM'] = 'container'
            self.assertEqual(firmware.setup_device('/dev/modulinkr-radio')[0], '/dev/modulinkr-radio')
            usb.st_rdev = os.makedev(1, 3)
            with self.assertRaisesRegex(firmware.RadioUpdateError, 'radio_gateway_usb_required'):
                firmware.setup_device('/dev/modulinkr-radio')

    def test_setup_only_proposes_a_write_for_an_older_or_different_build(self):
        for installed, expected in (('0.0.90+000000000001', 'update'), ('0.0.91+000000000001', 'update'),
                                    (self.metadata['version'], 'ready'), ('0.1.0+010203040506', 'ready')):
            with self.subTest(installed=installed), patch.object(firmware, 'setup_device', return_value=['tty']), \
                    patch.object(firmware.firmwaremeta, 'content_version', return_value=self.metadata['version']), \
                    patch.object(firmware, 'read_version', return_value=installed), \
                    patch.object(firmware, 'program') as program:
                phases = []
                firmware.prepare_setup(self.image, '/dev/ttyUSB0', {'action': 'check'},
                                       lambda phase, **_: phases.append(phase))
                self.assertEqual(phases, [expected])
                program.assert_not_called()

    def test_setup_rejects_replaced_device_and_unconfirmed_boot(self):
        port = '/dev/ttyUSB0'
        target = self.metadata['version']
        old = '0.0.90+000000000001'
        job = {'action': 'check'}
        with patch.object(firmware, 'setup_device', return_value=['first']) as device, \
                patch.object(firmware.firmwaremeta, 'content_version', return_value=target), \
                patch.object(firmware, 'read_version', return_value=old), \
                patch.object(firmware, 'program') as program:
            firmware.prepare_setup(self.image, port, job, lambda phase, **data: job.update(action=phase, **data))
            device.return_value = ['second']
            with self.assertRaisesRegex(firmware.RadioUpdateError, 'setup_radio_retry'):
                firmware.prepare_setup(self.image, port, job, self.fail)
            program.assert_not_called()
            device.return_value = ['first']
            phases = []
            with self.assertRaisesRegex(firmware.RadioUpdateError, 'radio_boot_unconfirmed'):
                firmware.prepare_setup(self.image, port, job, phases.append)
            self.assertEqual(phases, ['writing', 'verifying'])
            program.assert_called_once()

    def test_failure_and_timeout_restore_service_without_claiming_success(self):
        for code in ('radio_write_failed','radio_write_timeout','radio_boot_unconfirmed'):
            phases, actions, _, _ = self.run_update(firmware.RadioUpdateError(code))
            self.assertEqual(actions, ['pause','resume'])
            self.assertNotIn('completed', phases)

    def test_unconfirmed_boot_restores_service(self):
        with self.assertRaisesRegex(firmware.RadioUpdateError, 'radio_boot_unconfirmed'):
            self.run_update(versions=['0.0.90+000000000001','0.0.90+000000000001'])

    def test_invalid_image_never_pauses_services(self):
        with patch.object(firmware,'image_metadata',return_value=self.metadata), patch.object(firmware,'service_action') as action:
            with self.assertRaisesRegex(firmware.RadioUpdateError,'radio_image_changed'):
                firmware.update(self.image,'/dev/ttyUSB0','changed','a'*64,False,lambda _:None)
            action.assert_not_called()

    def test_nvs_is_preserved_and_unknown_layout_is_rejected(self):
        parts = firmware.image_parts(image_bytes())
        self.assertEqual([part[0] for part in parts],[0,0xE000])
        self.assertEqual(len(parts[0][1]),0x9000)
        broken=bytearray(image_bytes());struct.pack_into('<I',broken,0x8008,0x6000)
        with self.assertRaisesRegex(firmware.RadioUpdateError,'radio_partition_layout_unsupported'):
            firmware.image_parts(broken)

    def test_refuses_same_image_downgrade_and_unconfirmed_normal_update(self):
        for installed,code in [(self.metadata['version'],'radio_image_already_installed'),('0.1.0+010203040506','radio_downgrade_blocked'),('unidentified','radio_identity_unconfirmed')]:
            with patch.object(firmware,'image_metadata',return_value=self.metadata), patch.object(firmware,'validate_port',return_value='/dev/ttyUSB0'), patch.object(firmware,'read_version',return_value=installed), patch.object(firmware,'service_action') as action, patch.object(firmware,'program') as program:
                with self.assertRaisesRegex(firmware.RadioUpdateError,code):
                    firmware.update(self.image,'/dev/ttyUSB0',self.metadata['version'],self.metadata['image_id'],False,lambda _:None)
                program.assert_not_called()
                self.assertEqual([call.args[0] for call in action.call_args_list],['pause','resume'])

    def test_wrong_chip_fails_and_programmer_has_an_independent_time_limit(self):
        with patch.object(firmware.subprocess,'run',return_value=types.SimpleNamespace(returncode=1)) as run:
            with self.assertRaisesRegex(firmware.RadioUpdateError,'radio_write_failed'):
                firmware.program('/dev/ttyUSB0',firmware.image_parts(image_bytes()))
            command=run.call_args.args[0]
            self.assertEqual(command[:4],['/usr/bin/timeout','--signal=TERM','--kill-after=5s','150s'])
            self.assertIn('esp32s3',command)
            self.assertNotIn('--force',command)
            self.assertNotIn('--erase-all',command)

    def test_boot_check_retries_a_temporarily_missing_usb_after_reset(self):
        from unittest.mock import MagicMock
        connection=MagicMock()
        connection.__enter__.return_value=connection
        connection.open.side_effect=[firmware.serial.SerialException('usb reconnecting'),None]
        connection.readline.return_value=b'[fw] version=0.4.0+010203040506\n'
        with patch.object(firmware.serial,'Serial',return_value=connection), patch.object(firmware.time,'sleep'):
            self.assertEqual(firmware.read_version('/dev/serial/by-id/radio'),'0.4.0+010203040506')
        self.assertEqual(connection.open.call_count,2)

    def test_non_usb_or_missing_ports_are_rejected(self):
        for port in ('','/dev/ttyS0','/private/tmp/a','/dev/ttyUSB987654'):
            with self.assertRaises(firmware.RadioUpdateError): firmware.validate_port(port)


class ServiceGuardTests(unittest.TestCase):
    def test_restores_only_the_previous_state_and_arms_watchdog_before_pause(self):
        for active in (True,False):
            with tempfile.TemporaryDirectory() as directory:
                calls=[]
                def run(args,**_kwargs):
                    calls.append(args)
                    return types.SimpleNamespace(returncode=0 if active or args[1]!='is-active' else 3)
                service.control('pause',Path(directory),run)
                self.assertEqual(calls[1][0],'/usr/bin/systemd-run')
                self.assertEqual(calls[2][1],'stop')
                service.control('resume',Path(directory),run)
                self.assertEqual(any(args[1]=='start' for args in calls if args[0]=='/usr/bin/systemctl'),active)
                self.assertFalse((Path(directory)/'state.json').exists())

    def test_second_pause_is_rejected_until_service_is_restored(self):
        with tempfile.TemporaryDirectory() as directory:
            run=lambda *_args,**_kwargs:types.SimpleNamespace(returncode=0)
            service.control('pause',Path(directory),run)
            with self.assertRaisesRegex(RuntimeError,'radio_maintenance_active'):
                service.control('pause',Path(directory),run)


class RadioApiTests(unittest.TestCase):
    def setUp(self):
        app=FastAPI();app.include_router(radioapi.router)
        self.client=TestClient(app)
        with radioapi._update_lock: radioapi._update_jobs.clear()
        self.metadata=dict(version='0.0.91+010203040506',image_id='a'*64,size=100)
        self.body=dict(expected_version=self.metadata['version'],expected_image_id='a'*64,recovery=False)
        for target,value in [(firmware,'image_metadata'),(firmware,'ready'),(firmware,'validate_port'),(maintenanceapi,'check_operations')]:
            mocked=patch.object(target,value,return_value=self.metadata if value=='image_metadata' else True)
            mocked.start();self.addCleanup(mocked.stop)

    def test_recent_jobs_are_opt_in_and_keep_the_status_lookup(self):
        path = '/api/radio/firmware/status'
        self.assertEqual(self.client.get(path).status_code, 422)
        self.assertEqual(self.client.get(path, params={'recent': True}).json(), {'jobs': []})
        first = dict(id='a' * 32, version='1.0.0', state='done', finished_at=123)
        last = dict(id='b' * 32, version='1.1.0', state='running', started_at=124)
        with patch.dict(radioapi._update_jobs, {job['id']: job for job in (first, last)}):
            self.assertEqual(self.client.get(path, params={'recent': True}).json(), {'jobs': [last, first]})
            self.assertEqual(self.client.get(path, params={'id': first['id']}).json(), first)
            self.assertEqual(self.client.get(path, params={'id': 'missing'}).status_code, 404)

    def test_never_accepts_a_browser_port_or_image_path(self):
        for field in ('port','path','image','command'):
            response=self.client.post('/api/radio/firmware/update',json={**self.body,field:'from-browser'})
            self.assertEqual(response.status_code,400)
        self.assertEqual(self.client.get('/api/radio/firmware-bin').status_code,410)

    def test_detected_serial_port_is_passed_on_stdin_to_the_fixed_helper(self):
        port = '/dev/serial/by-id/radio'
        with patch.object(configapi, '_candidate_ports', return_value=[dict(port=port)]), \
                patch.object(configapi, 'GATEWAY_PORT', ''), \
                patch.object(Path, 'is_file', return_value=True), \
                patch.object(radioapi.subprocess, 'run',
                             return_value=types.SimpleNamespace(returncode=0, stdout='updated', stderr='')) as run:
            response = self.client.post('/api/radio/puerto', json={'port': port})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(configapi.GATEWAY_PORT, port)
            self.assertEqual(run.call_args.args[0],
                             ['sudo', '-n', '/usr/local/libexec/modulinkr-web/set_lora_port.sh'])
            self.assertEqual(run.call_args.kwargs['input'], port + '\n')

    def test_port_state_distinguishes_restart_failure_from_rejected_write(self):
        previous, port = '/dev/ttyUSB0', '/dev/ttyUSB1'
        for detail, expected, error in (
            ('ERROR: gateway_restart_failed_after_port_save', port, 'gateway_request_failed'),
            ('ERROR: serial_port_invalid', previous, 'ERROR: serial_port_invalid'),
        ):
            with self.subTest(detail=detail), \
                    patch.object(configapi, '_candidate_ports', return_value=[dict(port=port)]), \
                    patch.object(configapi, 'GATEWAY_PORT', previous), \
                    patch.object(radioapi, 'SET_PORT_SH', WEB.parent / 'pi-service/set_lora_port.sh'), \
                    patch.object(radioapi, '_sudo', return_value=(False, detail)), \
                    patch.object(radioapi, 'available_image', return_value=WEB), \
                    patch.object(radioapi, '_service_active', return_value=False), \
                    patch.object(radioapi, '_firmware_status', return_value={}), \
                    patch.object(radioapi.os.path, 'exists', return_value=True):
                with self.assertLogs(radioapi.LOG, level='WARNING') as logs:
                    response = self.client.post('/api/radio/puerto', json={'port': port})
                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.json(), {'error': error})
                self.assertEqual('radio.port_saved_restart_failed' in logs.output[0], expected == port)
                self.assertFalse(configapi._serial_lock.locked())
                state = self.client.get('/api/radio/estado').json()
                self.assertEqual(state['port'], expected)
                self.assertFalse(state['service_active'])

    def test_queues_a_single_job_keeps_it_running_after_post_and_releases_lock(self):
        started,finish=threading.Event(),threading.Event()
        def update(*args):
            started.set();finish.wait(2);args[-1]('completed')
        with patch.object(firmware,'update',side_effect=update):
            response=self.client.post('/api/radio/firmware/update',json=self.body)
            self.assertEqual(response.status_code,202,response.text)
            self.assertTrue(started.wait(1))
            job=response.json()['id']
            self.assertTrue(radioapi.firmware_update_active())
            self.assertEqual(self.client.post('/api/radio/firmware/update',json=self.body).status_code,409)
            self.assertEqual(self.client.get('/api/radio/firmware/status',params={'id':job}).json()['state'],'running')
            finish.set()
            for _ in range(100):
                if not radioapi.firmware_update_active():break
                __import__('time').sleep(.01)
            self.assertEqual(self.client.get('/api/radio/firmware/status',params={'id':job}).json()['state'],'done')
            self.assertFalse(configapi._serial_lock.locked())

    def test_changed_image_is_not_queued(self):
        response=self.client.post('/api/radio/firmware/update',json={**self.body,'expected_image_id':'b'*64})
        self.assertEqual(response.status_code,409)
        self.assertFalse(radioapi.firmware_update_active())
