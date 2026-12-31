"""Prueba las citas de actualización con un reloj y un instalador simulados."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'pi-web'), str(ROOT / 'pi-service')]
import update_gateway as updates
from cloud_client import CloudError

DUE = 1900000020
TOKEN = 'synthetic-human-token'
PLAN = dict(operation_id='a' * 32, component='gateway', sha256='b' * 64, scheduled_at=DUE)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(updates, 'STATE', self.root))
        self.enterContext(patch.object(updates, 'RUNTIME', self.root / 'runtime'))
        self.clock = self.enterContext(patch.object(updates.time, 'time', return_value=DUE-100))
        self.synced = self.enterContext(patch.object(updates, 'clock_synchronized', return_value=True))
        self.enterContext(patch('update_catalog.clock_synchronized', self.synced))
        self.remote = self.enterContext(patch.object(updates.cloud_runtime, 'request', side_effect=self.reply))
        self.server = dict(managed=True, separate_operations=True, busy=False, installed='1.0.0', prepared_sha256=PLAN['sha256'])
        self.gateway = dict(self.server)
        self.enterContext(patch.object(updates, 'server_management', return_value=self.server))
        self.enterContext(patch.object(updates, 'gateway_management', return_value=self.gateway))
        self.enterContext(patch.object(updates, 'installed_versions', return_value={'gateway':'1.0.0', 'server':'1.0.0'}))
        self.package = dict(version='1.0.1', sha256=PLAN['sha256'], requires={}, asset='gateway.tar.gz')
        self.enterContext(patch.object(updates, 'current_package', return_value=(None, self.package)))
        self.prepared = self.enterContext(patch.object(updates, 'prepared_package', return_value=True))
        self.matches = self.enterContext(patch.object(updates, 'package_matches', return_value=True))
        self.native_install = updates.install_gateway
        self.launch = self.enterContext(patch.object(updates, 'install_gateway'))
        import maintenanceapi
        self.enterContext(patch.object(maintenanceapi, 'pending', return_value=False))
        self.enterContext(patch.object(maintenanceapi, 'check_operations'))
        self.enterContext(patch.object(updates, 'update_status', side_effect=lambda: dict(schedule=updates.read_schedule())))
        self.request = SimpleNamespace(state=SimpleNamespace(server_update_bearer=TOKEN))
        self.state = 'unknown'

    def reply(self, method, path, *, body=None, params=None, bearer=None, **options):
        self.assertEqual(path, 'updates/schedules')
        if method == 'GET':
            self.assertEqual(params, {'operation_id': PLAN['operation_id']})
            self.assertIsNone(bearer)
        else:
            self.assertEqual(method, 'POST')
            action = body['action']
            self.assertEqual(bearer, None if action == 'execute' else TOKEN)
            self.assertEqual(set(body), set(PLAN) | {'action'})
            self.state = {'execute':'accepted', 'reserve':'scheduled', 'cancel':'cancelled'}[action]
        return dict(accepted=True, operation_id=PLAN['operation_id'], state=self.state)

    def change(self, action='reserve', **fields):
        data = updates.Schedule(**dict(PLAN, action=action, **fields))
        return updates.schedule_update(data, self.request)['schedule']

    def tick(self, when):
        self.clock.return_value = when
        updates.schedule_tick()
        return updates.read_schedule()['state']

    def test_unreliable_time_cannot_dispatch_or_consume_the_reservation(self):
        self.change()
        self.synced.return_value = False
        self.assertEqual(self.tick(DUE + 5), 'scheduled')
        self.assertEqual(self.tick(DUE + 90), 'scheduled')
        self.remote.assert_called_once()
        self.launch.assert_not_called()
        self.synced.return_value = True
        self.assertEqual(self.tick(DUE + 60), 'missed')
        self.launch.assert_not_called()

    def test_server_waits_for_synchronization_inside_the_minute(self):
        self.change(component='server')
        self.synced.return_value = False
        self.assertEqual(self.tick(DUE + 5), 'scheduled')
        self.remote.assert_called_once()
        self.synced.return_value = True
        self.assertEqual(self.tick(DUE + 59), 'accepted')
        self.assertEqual(self.remote.call_count, 2)

    def test_submit_execute_and_verify_version(self):
        self.assertEqual(self.change()['state'], 'scheduled')
        self.assertNotIn(TOKEN, (self.root / 'schedule.json').read_text())
        self.assertEqual(self.tick(DUE-1), 'scheduled')
        self.launch.assert_not_called()
        self.assertEqual(self.tick(DUE), 'accepted')
        self.assertEqual(self.tick(DUE+1), 'accepted')
        self.launch.assert_called_once()
        self.gateway['installed'] = '1.0.1'
        self.assertEqual(self.tick(DUE+70), 'installed')
        self.launch.assert_called_once()

    def test_server_installs_remotely_and_failure_remains_visible(self):
        self.change(component='server')
        self.assertEqual(self.tick(DUE+59), 'accepted')
        self.launch.assert_not_called()
        self.server['progress'] = dict(phase='rolled_back', sha256=PLAN['sha256'], updated_at=DUE+64)
        self.assertEqual(self.tick(DUE+65), 'failed')

    def test_cancel_requires_same_operation_and_blocks_overlap(self):
        self.change()
        with self.assertRaises(HTTPException):
            self.change(operation_id='f' * 32)
        with self.assertRaises(HTTPException):
            self.change('cancel', component='server')
        with self.assertRaises(HTTPException):
            updates.run_operation('gateway', 'install', self.request, PLAN['sha256'])
        self.assertEqual(self.change('cancel')['state'], 'cancelled')
        self.assertEqual(self.tick(DUE), 'cancelled')
        self.launch.assert_not_called()

    def test_expired_minute_and_busy_gateway_never_launch_late(self):
        self.change()
        self.gateway['busy'] = True
        self.assertEqual(self.tick(DUE), 'scheduled')
        self.gateway['busy'] = False
        self.assertEqual(self.tick(DUE+60), 'missed')
        self.assertEqual(self.tick(DUE+120), 'missed')
        self.launch.assert_not_called()

    def test_revalidate_permissions_before_executing(self):
        self.change()
        self.remote.side_effect = CloudError('update_schedule_denied', 403)
        self.assertEqual(self.tick(DUE), 'denied')
        self.launch.assert_not_called()

    def test_revalidate_package_content_before_execution(self):
        self.change()
        self.matches.return_value = False
        self.assertEqual(self.tick(DUE), 'failed')
        self.assertEqual(self.remote.call_count, 1)
        self.launch.assert_not_called()

    def test_lost_execution_response_is_reconciled_without_replaying_server_install(self):
        self.change(component='server')
        self.remote.side_effect = CloudError('api_unavailable')
        self.assertEqual(self.tick(DUE), 'executing')
        self.assertEqual(self.tick(DUE+60), 'executing')
        self.state = 'accepted'
        self.remote.side_effect = self.reply
        self.assertEqual(self.tick(DUE+61), 'accepted')
        self.assertEqual(self.remote.call_args.args[0], 'GET')
        self.server['installed'] = '1.0.1'
        self.assertEqual(self.tick(DUE+120), 'installed')
        self.launch.assert_not_called()

    def test_gateway_authorization_recovered_in_same_minute_launches_once(self):
        self.change()
        self.remote.side_effect = CloudError('api_unavailable')
        self.assertEqual(self.tick(DUE), 'executing')
        self.state = 'accepted'
        self.remote.side_effect = self.reply
        self.assertEqual(self.tick(DUE+20), 'accepted')
        self.assertEqual(self.tick(DUE+40), 'accepted')
        self.launch.assert_called_once()

    def test_gateway_permit_returned_after_deadline_never_launches(self):
        self.change()
        def delayed(*args, **kwargs):
            self.clock.return_value = DUE + 60
            return self.reply(*args, **kwargs)
        self.remote.side_effect = delayed
        self.assertEqual(self.tick(DUE+59), 'missed')
        self.launch.assert_not_called()

    def test_gateway_authorization_lost_while_offline_expires_without_another_start(self):
        self.change()
        self.remote.side_effect = CloudError('api_unavailable')
        self.assertEqual(self.tick(DUE), 'executing')
        self.assertEqual(self.tick(DUE + 60), 'missed')
        self.remote.side_effect = self.reply
        self.state = 'accepted'
        self.assertEqual(self.tick(DUE + 65), 'missed')
        self.launch.assert_not_called()

    def test_unconfirmed_reservation_cannot_block_operations_after_the_minute(self):
        self.remote.side_effect = CloudError('api_unavailable')
        with self.assertRaises(HTTPException):
            self.change(component='server')
        self.assertEqual(self.tick(DUE), 'reserving')
        self.assertEqual(self.tick(DUE + 60), 'missed')
        self.launch.assert_not_called()

    def test_compose_receives_the_original_minute(self):
        self.change()
        self.launch.side_effect = self.native_install
        with (patch.object(updates, 'GATEWAY_UPDATE_SOCKET', 'local'),
              patch.object(updates, 'gateway_worker', return_value={'accepted': True}) as worker):
            self.assertEqual(self.tick(DUE + 59), 'accepted')
            worker.assert_called_once_with(dict(action='install', sha256=PLAN['sha256'], scheduled_at=DUE))
        self.gateway['progress'] = dict(phase='failed', sha256=PLAN['sha256'], updated_at=DUE+60,
                                        code='update_schedule_missed')
        self.assertEqual(self.tick(DUE+61), 'missed')

    def test_delayed_native_installer_reports_missed_instead_of_failed(self):
        import update_install
        self.change()
        self.launch.side_effect = self.native_install
        with patch.object(updates, 'GATEWAY_UPDATE_SOCKET', None), patch.object(updates.subprocess, 'run') as start:
            self.assertEqual(self.tick(DUE + 59), 'accepted')
            start.assert_called_once()
        request = updates.value_at(self.root / 'gateway-request.json')
        self.assertEqual(request, dict(sha256=PLAN['sha256'], scheduled_at=DUE, requested_at=DUE + 59))
        self.clock.return_value = DUE + 60
        with (patch.multiple(update_install, INBOX=self.root, STATE=updates.RUNTIME, ROOT=self.root / 'runtime-root'),
              patch.object(update_install, 'protected_directory'), patch.object(update_install.os, 'geteuid', return_value=0),
              patch.object(sys, 'argv', ['update_install.py', 'gateway']), patch.object(update_install, 'apply') as apply):
            updates.RUNTIME.mkdir()
            updates.write_bytes(updates.RUNTIME / 'status.json', updates.canonical(dict(phase='rolled_back', updated_at=DUE-1)))
            with self.assertRaises(SystemExit):
                update_install.main()
            apply.assert_not_called()
        progress = updates.value_at(updates.RUNTIME / 'status.json')
        self.assertEqual(progress['code'], 'update_schedule_missed')
        self.assertEqual(progress['sha256'], PLAN['sha256'])
        self.assertEqual(self.tick(DUE + 61), 'missed')
        self.launch.assert_called_once()

    def test_invalid_checkpoint_never_triggers_installation(self):
        (self.root / 'schedule.json').write_text('{}')
        with self.assertRaises(updates.UpdateError):
            self.tick(DUE)
        self.launch.assert_not_called()

    def test_session_origin_and_csrf_gate_the_http_route(self):
        from fastapi import Depends, FastAPI
        from fastapi.testclient import TestClient
        from test_user_management_api import Manager
        import web_service
        manager = Manager()
        manager.item.adapter.claims = dict(sub='synthetic-operator')
        manager.item.access = dict(canManage=True)
        self.enterContext(patch.object(web_service, 'IDENTITY', manager))
        self.enterContext(patch.object(web_service.setup_state, 'request_origin', return_value=manager.settings.public_origin))
        app = FastAPI()
        app.include_router(updates.router, dependencies=[Depends(web_service.require_auth)])
        client = self.enterContext(TestClient(app, base_url=manager.settings.public_origin))
        client.cookies.set('modulinkr_s', 'synthetic-session')
        path, data = '/api/updates/schedules', dict(PLAN, action='reserve')
        headers = {'origin': manager.settings.public_origin, 'x-modulinkr-csrf':'synthetic-csrf'}
        self.assertEqual(client.post(path, headers={'origin':headers['origin']}, json=data).status_code, 401)
        self.assertEqual(client.post(path, headers=dict(headers, origin='https://elsewhere.test'), json=data).status_code, 403)
        manager.item.access = dict(canManage=False, permissions=['firmware.install','gateway.configure'])
        self.assertEqual(client.post(path, headers=headers, json=data).status_code, 403)
        self.remote.assert_not_called()
        manager.item.access = dict(canManage=True)
        self.assertEqual(client.post(path, headers=headers, json=data).json()['schedule']['state'], 'scheduled')

    def test_strict_schedule_and_admin_required(self):
        for invalid in [dict(component='nodes'), dict(action='execute'), dict(scheduled_at=str(DUE)),
                        dict(operation_id='1234'), dict(sha256='x'), dict(scheduled_at=60 * 2**53)]:
            with self.assertRaises(ValidationError):
                updates.Schedule(**dict({'action':'reserve', **PLAN}, **invalid))
        for when in (DUE+1, DUE-120):
            with self.assertRaises((HTTPException, ValidationError)):
                self.change(scheduled_at=when)
        self.request.state = SimpleNamespace()
        with self.assertRaises(HTTPException) as error:
            self.change()
        self.assertEqual(error.exception.status_code, 403)
        self.remote.assert_not_called()
