"""Comprueba la vigencia de la cita al recibirla y al iniciar la instalación."""
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'gateway/pi-service'), str(ROOT / 'server/api')]
import compose_update_worker as compose
import server_update_worker as native
import update_install

DUE = 1900000020
DIGEST = 'a' * 64


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.clock = self.enterContext(patch('time.time', return_value=DUE + 59))
        self.synced = self.enterContext(patch('update_catalog.clock_synchronized', return_value=True))

    def test_worker_message_only_allows_an_integer_minute_for_install(self):
        for handler in (native.Handler, compose.Handler):
            for action, extra, accepted in (
                    ('install', {}, True), ('download', {}, True), ('install', {'scheduled_at': DUE}, True),
                    ('download', {'scheduled_at': DUE}, False), ('install', {'scheduled_at': None}, False),
                    ('install', {'scheduled_at': True}, False), ('install', {'scheduled_at': DUE + 1}, False),
                    ('install', {'scheduled_at': DUE, 'extra': 1}, False)):
                with self.subTest(worker=handler, action=action, extra=extra):
                    request = Mock()
                    message = dict(action=action, sha256=DIGEST, **extra)
                    request.rfile = io.BytesIO(json.dumps(message).encode() + b'\n')
                    request.wfile = io.BytesIO()
                    worker = request.server if handler is native.Handler else request.server.operations
                    worker.submit.return_value = {'accepted': True}
                    handler.handle(request)
                    if accepted:
                        worker.submit.assert_called_once_with(action, DIGEST, extra.get('scheduled_at'))
                    else:
                        worker.submit.assert_not_called()
                        self.assertEqual(json.loads(request.wfile.getvalue()), {'error': 'update_request_invalid'})

    def test_compose_gate_after_package_verification_on_both_targets(self):
        for component in ('gateway', 'server'):
            for start, finish, allowed in ((59, 59, True), (60, 60, False), (59, 60, False), (-1, 0, False)):
                with self.subTest(component=component, start=start, finish=finish):
                    self.clock.return_value = DUE + start
                    controller = Mock(state=self.root, journal=self.root / 'journal')
                    operation = compose.Operations(controller, Mock(component=component))

                    def prepare(*args):
                        self.clock.return_value = DUE + finish
                        return {'version': '2.0.0', 'requires': {}}

                    operation.install_input = Mock(side_effect=prepare)
                    with patch.object(threading.Thread, 'start', lambda thread: thread.run()):
                        self.assertEqual(operation.submit('install', DIGEST, DUE), {'accepted': True})
                    status = json.loads(operation.progress_file.read_bytes())
                    self.assertFalse(operation.lock.locked())
                    self.assertEqual(controller.apply.call_count, int(allowed))
                    if allowed:
                        self.assertEqual(status['phase'], 'completed')
                    else:
                        self.assertEqual(status['code'], 'update_schedule_missed')
                        self.assertEqual(status['sha256'], DIGEST)

    def test_server_thread_propagates_minute_or_expires_before_launch(self):
        worker = native.Worker.__new__(native.Worker)
        worker.operation = threading.Lock()
        with (patch.object(native, 'STATE', self.root / 'status.json'),
              patch.object(native, 'DISTRIBUTION', Mock()), patch.object(native, 'prepared_digest', return_value=DIGEST),
              patch.object(threading.Thread, 'start', lambda thread: thread.run()),
              patch.object(native.subprocess, 'run', return_value=Mock(returncode=0)) as run):
            worker.submit('install', DIGEST, DUE)
            self.assertEqual(run.call_args.args[0][-2:], ['--scheduled-at', str(DUE)])
            self.clock.return_value += 1
            worker.submit('install', DIGEST, DUE)
            run.assert_called_once()
            self.assertEqual(native.read_record(native.STATE)['code'], 'update_schedule_missed')
            self.assertFalse(worker.operation.locked())
            worker.submit('install', DIGEST)
            self.assertNotIn('--scheduled-at', run.call_args.args[0])
            self.assertEqual(run.call_count, 2)

    def test_loss_of_sync_after_checking_the_package_stops_the_installation(self):
        command = ['update_install.py', 'server', '--sha256', DIGEST, '--scheduled-at', str(DUE)]
        self.synced.side_effect = [True, False]
        with (patch.multiple(update_install, ROOT=self.root, STATE=self.root),
              patch.object(update_install, 'protected_directory'), patch.object(update_install.os, 'geteuid', return_value=0),
              patch.object(sys, 'argv', command), patch.object(update_install, 'apply') as apply,
              patch.object(update_install, 'server_input', return_value=(Mock(data={'packages': {}}), self.root)),
              self.assertRaises(SystemExit)):
            update_install.main()
        apply.assert_not_called()
        status = json.loads((self.root / 'server-status.json').read_bytes())
        self.assertEqual(status['code'], 'update_schedule_unavailable')

    def test_server_installer_started_after_dispatch_rechecks_deadline(self):
        command = ['update_install.py', 'server', '--sha256', DIGEST, '--scheduled-at', str(DUE)]
        with (patch.multiple(update_install, ROOT=self.root, STATE=self.root),
              patch.object(update_install, 'protected_directory'), patch.object(update_install.os, 'geteuid', return_value=0),
              patch.object(sys, 'argv', command), patch.object(update_install, 'apply') as apply,
              patch.object(update_install, 'server_input') as fetch):
            catalog = Mock(data={'packages': {}})
            fetch.return_value = (catalog, self.root)
            update_install.main()
            apply.assert_called_once_with('server', catalog, self.root, DIGEST)
            self.clock.return_value += 1
            with self.assertRaises(SystemExit):
                update_install.main()
            fetch.assert_called_once()
            apply.assert_called_once()
            status = json.loads((self.root / 'server-status.json').read_bytes())
            self.assertEqual(status['code'], 'update_schedule_missed')
            self.assertEqual(status['sha256'], DIGEST)
