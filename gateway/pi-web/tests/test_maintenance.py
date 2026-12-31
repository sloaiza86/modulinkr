"""Comprueba reinicios con systemd simulado, sin ejecutar acciones del equipo."""
import ast
import asyncio
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch, Mock

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB.parent / 'pi-service'))
from sqlite_contention import gateway_connect
spec = importlib.util.spec_from_file_location('maintenance', WEB.parent / 'pi-service' / 'maintenance.py')
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)


class HttpError(Exception):
    def __init__(self, code, detail):
        self.status_code, self.detail = code, detail


def api_functions(**values):
    tree = ast.parse((WEB / 'maintenanceapi.py').read_text())
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    for node in nodes:
        node.decorator_list = []
    ns = dict(HTTPException=HttpError, Request=object, sqlite3=sqlite3, gateway_connect=gateway_connect,
              Path=Path, closing=contextlib.closing,
              json=json, time=time, LOG=Mock())
    ns.update(values)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(WEB / 'maintenanceapi.py'), 'exec'), ns)
    return ns


def snapshot(web='a', communications='b', boot='boot', active=True):
    return {'boot': boot, 'web': {'id': web, 'active': active},
            'communications': {'id': communications, 'active': active}}


class MaintenanceTests(unittest.TestCase):
    def test_reconnection_alone_is_not_a_restart(self):
        op = {'target': 'web', 'before': snapshot(), 'requested_at': 100}
        self.assertEqual(control.outcome(op, snapshot(), 110), 'pending')
        self.assertEqual(control.outcome(op, snapshot(), 281), 'timeout')

    def test_only_selected_service_confirms_recovery(self):
        op = {'target': 'communications', 'before': snapshot(), 'requested_at': 100}
        self.assertEqual(control.outcome(op, snapshot(web='new'), 110), 'pending')
        self.assertEqual(control.outcome(op, snapshot(communications='new'), 110), 'completed')
        self.assertEqual(control.outcome(op, snapshot(communications='new', active=False), 110), 'pending')

    def test_reboot_requires_new_boot_and_both_services(self):
        op = {'target': 'gateway', 'before': snapshot(), 'requested_at': 100}
        self.assertEqual(control.outcome(op, snapshot(web='new'), 110), 'pending')
        self.assertEqual(control.outcome(op, snapshot(boot='new', active=False), 110), 'pending')
        self.assertEqual(control.outcome(op, snapshot(boot='new'), 110), 'completed')

    def test_arbitrary_commands_are_rejected(self):
        with patch.object(control.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                control.restart('web; reboot')
            run.assert_not_called()

    def test_schedule_is_delayed_and_persistent(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryFile() as lock:
            state = Path(directory) / 'operation.json'
            with patch.object(control, 'STATE', state), patch.object(control, 'snapshot', return_value=snapshot()), \
                 patch.object(control.os, 'geteuid', return_value=0), patch.object(control, 'open', return_value=contextlib.nullcontext(lock), create=True), \
                 patch.object(control.subprocess, 'run') as run:
                result = control.restart('communications')
                args = run.call_args.args[0]
                self.assertIn('--on-active=3s', args)
                self.assertEqual(args[-3:], [control.SYSTEMCTL, 'restart', 'modulinkr-gateway.service'])
                self.assertEqual(json.loads(state.read_text())['id'], result['operation']['id'])
                with self.assertRaises(RuntimeError):
                    control.restart('gateway')
                self.assertEqual(run.call_count, 1)

    def test_api_requires_explicit_browser_header_and_whitelist(self):
        ns = api_functions()
        ns['check_operations'] = Mock()
        ns['run'] = Mock(return_value={'operation': {}})
        with self.assertRaises(HttpError) as error:
            ns['reiniciar']('web', types.SimpleNamespace(headers={}))
        self.assertEqual(error.exception.status_code, 403)
        with self.assertRaises(HttpError) as error:
            ns['reiniciar']('anything', types.SimpleNamespace(headers={'x-modulinkr-maintenance': '1'}))
        self.assertEqual(error.exception.status_code, 400)
        ns['run'].assert_not_called()
        ns['reiniciar']('web', types.SimpleNamespace(headers={'x-modulinkr-maintenance': '1'}))
        ns['run'].assert_called_once_with('web', privileged=True)

    def test_usb_and_network_updates_block_restart(self):
        connection = sqlite3.connect(':memory:')
        self.addCleanup(connection.close)
        connection.execute('CREATE TABLE fw_bcast (state TEXT)')
        lock = threading.Lock()
        ns = api_functions(configapi=types.SimpleNamespace(_serial_lock=lock),
                           netstatus=types.SimpleNamespace(_conn=lambda: contextlib.nullcontext(connection)))
        ns['check_operations']()
        connection.execute("INSERT INTO fw_bcast VALUES ('sending')")
        with self.assertRaises(HttpError):
            ns['check_operations']()
        connection.execute("UPDATE fw_bcast SET state='done'")
        with lock, self.assertRaises(HttpError):
            ns['check_operations']()

    def test_modbus_respects_campaign_windows_and_keeps_installation_guards(self):
        from datetime import datetime
        from firmware_network_wire import INSTALL

        connection = sqlite3.connect(':memory:')
        self.addCleanup(connection.close)
        connection.executescript("""
            CREATE TABLE fw_bcast (id INTEGER PRIMARY KEY, state TEXT);
            CREATE TABLE fw_bcast_install (bcast_id INTEGER, state TEXT);
            CREATE TABLE firmware_campaigns (campaign_id TEXT, state TEXT, settings_json TEXT);
            CREATE TABLE firmware_campaign_jobs (bcast_id INTEGER, campaign_id TEXT);
            CREATE TABLE firmware_network_requests (op INTEGER, sent_at REAL, expires REAL, state TEXT);
            INSERT INTO fw_bcast VALUES (1,'sending');
            INSERT INTO firmware_campaign_jobs VALUES (1,'campaign');
        """)
        settings = dict(timezone='UTC', start_time='22:00', end_time='03:00',
                        starts_at='2026-11-01T22:00:00+00:00', max_windows=2)
        connection.execute("INSERT INTO firmware_campaigns VALUES ('campaign','paused',?)", (json.dumps(settings),))
        ns = api_functions(configapi=types.SimpleNamespace(_serial_lock=threading.Lock()),
                           netstatus=types.SimpleNamespace(_conn=lambda: contextlib.nullcontext(connection)))
        check = ns['check_operations']

        def at(value):
            return patch.object(time, 'time', return_value=datetime.fromisoformat(value+'+00:00').timestamp())

        with at('2026-11-02T02:00:00'):
            check(include_commands=False)
            with self.assertRaises(HttpError):
                check()
            connection.execute("UPDATE firmware_campaigns SET state='scheduled'")
            with self.assertRaises(HttpError):
                check(include_commands=False)
        with at('2026-11-02T03:00:00'):
            check(include_commands=False)
            connection.execute("INSERT INTO fw_bcast_install VALUES (1,'pending')")
            check(include_commands=False)
            connection.execute("UPDATE fw_bcast_install SET state='installing'")
            with self.assertRaises(HttpError):
                check(include_commands=False)
            connection.execute("UPDATE fw_bcast_install SET state='done'")
            connection.execute("INSERT INTO firmware_network_requests VALUES (?,?,?,'cancelled')",
                               (INSTALL, time.time()-2, time.time()+15))
            with self.assertRaises(HttpError):
                check(include_commands=False)
            connection.execute("UPDATE firmware_network_requests SET expires=?", (time.time(),))
            check(include_commands=False)
            connection.execute("INSERT INTO fw_bcast VALUES (2,'sending')")
            with self.assertRaises(HttpError):
                check(include_commands=False)
            connection.execute("DELETE FROM fw_bcast WHERE id=2")
        with at('2026-11-02T22:00:00'):
            with self.assertRaises(HttpError):
                check(include_commands=False)

    def test_http_guard_blocks_concurrent_changes(self):
        tree = ast.parse((WEB / 'web_service.py').read_text())
        node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'maintenance_guard')
        node.decorator_list = []
        async def threaded(fn):
            return fn()
        async def respond(request):
            return 'accepted'
        ns = dict(Request=object, HTTPException=HttpError,
                  JSONResponse=lambda **kw: kw, run_in_threadpool=threaded,
                  maintenanceapi=types.SimpleNamespace(pending=lambda: False),
                  BackupJobs=types.SimpleNamespace(active=lambda: False),
                  radioapi=types.SimpleNamespace(firmware_update_active=lambda: False),
                  update_gateway=types.SimpleNamespace(installation_pending=lambda: False),
                  RESTORE_PATHS=frozenset(('/api/setup/backups/apply', '/api/backups/restore', '/api/server-recovery/restore')),
                  _active_writes=1, _exclusive_write=False)
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'guard', 'exec'), ns)
        request = types.SimpleNamespace(method='POST', url=types.SimpleNamespace(path='/api/mantenimiento/reiniciar/web'))
        result = asyncio.run(ns['maintenance_guard'](request, respond))
        self.assertEqual(result['status_code'], 409)
        request.url.path = '/api/backups/restore'
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond))['status_code'], 409)
        ns['_active_writes'] = 0
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond)), 'accepted')
        request.url.path = '/api/mantenimiento/reiniciar/web'
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond)), 'accepted')
        self.assertEqual(ns['_active_writes'], 0)
        ns['BackupJobs'].active = lambda: True
        request.url.path = '/api/config/mesh/enviar'
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond)),
                         {'status_code': 409, 'content': {'error': 'gateway_operation_busy'}})
        request.method = 'GET'
        request.url.path = '/api/backups/restore/test-job'
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond)), 'accepted')
        request.method = 'POST'
        ns['BackupJobs'].active = lambda: False
        ns['radioapi'].firmware_update_active = lambda: True
        request.url.path = '/api/config/mesh/enviar'
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond))['status_code'], 409)
        self.assertFalse(ns['_exclusive_write'])
        ns['radioapi'].firmware_update_active = lambda: False
        ns['update_gateway'].installation_pending = lambda: True
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond)),
                         {'status_code': 409, 'content': {'error': 'update_gateway_busy'}})
        request.url.path = '/api/updates/install/gateway'
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond)), 'accepted')
        ns['update_gateway'].installation_pending = lambda: False
        ns['maintenanceapi'].pending = lambda: True
        request.url.path = '/api/config/escribir'
        self.assertEqual(asyncio.run(ns['maintenance_guard'](request, respond)),
                         {'status_code': 409, 'content': {'error': 'gateway_maintenance_busy'}})

    def test_restore_lock_is_visible_while_the_worker_uses_it(self):
        from backup_jobs import BackupJobs, BackupStoreError
        from setup_state import runtime_write_access

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(root / 'identity.json')}):
                self.assertFalse(BackupJobs.active())
                with runtime_write_access() as allowed:
                    self.assertTrue(allowed)
                    self.assertFalse(BackupJobs.active())
                    jobs = BackupJobs(root / 'backups/jobs')
                    with self.assertRaisesRegex(BackupStoreError, 'backup_restore_running'):
                        jobs._lock()
                with jobs._lock():
                    self.assertTrue(BackupJobs.active())
                    with runtime_write_access() as allowed:
                        self.assertFalse(allowed)
                self.assertFalse(BackupJobs.active())
                with runtime_write_access() as allowed:
                    self.assertTrue(allowed)

    def test_gateway_leaves_radio_and_mqtt_control_queues_idle_during_restore(self):
        from backup_jobs import BackupJobs
        from gateway_service import GatewayService

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'backups').mkdir(mode=0o700)
            jobs = BackupJobs(root / 'backups/jobs')
            service = Mock(migration_radio_profile='nuevo')
            campaigns = Mock()
            with patch.dict(os.environ, {'MODULINKR_IDENTITY_CONFIG': str(root / 'identity.json')}):
                with jobs._lock():
                    GatewayService._drain_runtime_controls(service, campaigns)
                    GatewayService._advance_radio_controls(service, 1)
                self.assertEqual(service.mock_calls, [])
                campaigns.assert_not_called()
                with patch('gateway_service.mesh_config.tick'), patch('gateway_service.node_commands.tick'), \
                        patch('gateway_service.raw_commands.tick'), patch('gateway_service.node_maintenance.tick'):
                    GatewayService._drain_runtime_controls(service, campaigns)
                    GatewayService._advance_radio_controls(service, 2)
                campaigns.assert_called_once_with()
                service.mqtt.drain_commands.assert_called_once_with(service)
                service.migration_distribution_tick.assert_called_once_with(2)
                service.config_tick.assert_called_once_with(2)


if __name__ == '__main__':
    unittest.main()
