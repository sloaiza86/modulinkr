"""Prueba el registro duradero y la proyección de avisos de firmware."""

from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import firmware_attempts as attempts
import supervision
import user_permissions


class FirmwareAttemptsTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.database = Path(directory) / 'gateway.sqlite'
        self.database.touch()
        self.enterContext(patch.object(attempts.netstatus, 'DB_PATH', str(self.database)))
        self.notification_path = Path(directory) / 'notifications.json'
        app = FastAPI()
        app.include_router(attempts.router)
        self.client = self.enterContext(TestClient(app))
        self.operation = dict(operation_id='a' * 32, origin=2, device_uid='b' * 12, version='0.0.105')

    def submit(self, state, **details):
        return self.client.post('/api/firmware/attempts/usb', headers={'X-Modulinkr-Events': '1'},
                                json={**self.operation, **details, 'state': state})

    def test_usb_history_distinguishes_unconfirmed_installs_and_keeps_failure_links(self):
        def history(limit=10):
            return self.client.get('/api/firmware/attempts', params={
                'channel': 'usb', 'include_results': True, 'limit': limit}).json()['attempts']

        with sqlite3.connect(self.database) as conn:
            attempts.events.initialize(conn)
            attempts.events.append(conn, 'firmware.usb.requested', data={'kind': 'radio'})
            attempts.events.append(conn, 'firmware.usb.confirmed', data={'kind': 'node', 'state': 'confirmed'})
        self.assertEqual(history(), [])
        self.assertEqual(self.submit('requested').status_code, 200)
        self.assertEqual([row['state'] for row in history()], ['requested'])
        self.assertEqual(self.submit('confirmed').status_code, 200)
        self.assertEqual([row['state'] for row in history()], ['confirmed'])
        self.operation['operation_id'] = 'c' * 32
        self.assertEqual(self.submit('requested').status_code, 200)
        failure = self.submit('failed', phase='preparation', reason='device_changed').json()['event_id']
        self.assertCountEqual([row['state'] for row in history()], ['confirmed', 'failed'])
        self.assertEqual(len(history(1)), 1)
        previous = self.client.get('/api/firmware/attempts', params={'channel': 'usb', 'attempt': failure})
        self.assertEqual([row['attempt_id'] for row in previous.json()['attempts']], [failure])

    def test_terminal_result_requires_original_attempt_and_matches_retries(self):
        failure = dict(phase='preparation', reason='downgrade_blocked')
        self.assertEqual(self.submit('failed', **failure).status_code, 409)
        request = self.submit('requested')
        self.assertEqual(request.status_code, 200)
        self.assertEqual(self.submit('requested').json(), request.json())
        self.assertEqual(self.submit('failed', **failure, device_uid='c' * 12).status_code, 409)
        self.assertEqual(self.submit('failed', **failure, version='0.0.107').status_code, 409)
        result = self.submit('failed', **failure)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.submit('failed', **failure).json(), result.json())
        self.assertEqual(self.submit('confirmed').status_code, 409)
        rows = self.client.get('/api/firmware/attempts', params={'channel': 'usb'}).json()['attempts']
        self.assertEqual([(row['phase'], row['reason'], row['version']) for row in rows],
                         [('preparation', 'downgrade_blocked', '0.0.105')])

    def test_reason_is_limited_by_phase_and_firmware_permission_is_separate(self):
        self.assertEqual(self.submit('requested').status_code, 200)
        self.assertEqual(self.submit('failed', phase='preparation', reason='flash_write_failed').status_code, 400)
        self.assertEqual(self.submit('failed', phase='installation', reason='serial_number=private').status_code, 400)
        self.assertEqual(self.submit('confirmed').status_code, 200)
        self.assertEqual(self.client.get('/api/firmware/attempts', params={'channel': 'usb'}).json(), {'attempts': []})
        self.assertEqual(user_permissions.required_permissions('POST', '/api/firmware/attempts/usb'), ('firmware.install',))
        self.assertEqual(user_permissions.required_permissions('POST', '/api/logs/usb'), ('nodes.configure',))
        user_permissions.authorize('GET', '/api/config/rak', {'permissions': ['firmware.install']})
        with self.assertRaises(HTTPException):
            user_permissions.authorize('POST', '/api/logs/usb', {'permissions': ['firmware.install']})

    def test_usb_identity_does_not_take_name_from_a_different_atom(self):
        with sqlite3.connect(self.database) as conn:
            conn.execute('CREATE TABLE node_catalog (origin_id INTEGER, node_name TEXT)')
            conn.execute("INSERT INTO node_catalog VALUES (2, 'Otro nodo')")
            conn.execute('CREATE TABLE identity_bindings (origin INTEGER, uid TEXT, conflict INTEGER)')
            conn.execute('INSERT INTO identity_bindings VALUES (2, ?, 0)', ('f' * 12,))
        self.assertEqual(self.submit('requested').status_code, 200)
        self.assertEqual(self.submit('failed', phase='preparation', reason='device_changed').status_code, 200)
        rows = self.client.get('/api/firmware/attempts', params={'channel': 'usb'}).json()['attempts']
        self.assertIsNone(rows[0]['node_name'])

    def test_notifications_deep_link_and_can_be_read_only_by_v2_feed(self):
        self.assertEqual(self.submit('requested').status_code, 200)
        failed = self.submit('failed', phase='preparation', reason='image_unavailable').json()['event_id']
        with sqlite3.connect(self.database) as conn:
            blocked = attempts.record_campaign_block(conn, 'b' * 32, 'campaign_image_unavailable')
            self.assertEqual(blocked, attempts.record_campaign_block(conn, 'b' * 32, 'campaign_image_unavailable'))
            notices = supervision.Notifications(self.notification_path)
            notices.operations(conn, time.time())
            notices.operations(conn, time.time())
            notices.save(time.time())
        notices = supervision.Notifications(self.notification_path)
        self.assertEqual(notices.snapshot()['events'], [])
        notices.read()
        visible = notices.snapshot(firmware_attempts=True)
        self.assertEqual(visible['unread'], 2)
        links = {item['id']: item['href'] for item in visible['events']}
        self.assertEqual(links[failed], f'#/configuracion/nodo/firmware?channel=usb&attempt={failed}')
        self.assertEqual(links[blocked], f'#/configuracion/nodo/firmware?channel=campaign&attempt={blocked}')
        notices.read([failed], firmware_attempts=True)
        self.assertEqual(notices.snapshot(firmware_attempts=True)['unread'], 1)
        rows = self.client.get('/api/firmware/attempts', params={'channel': 'campaign', 'attempt': blocked}).json()['attempts']
        self.assertEqual([row['attempt_id'] for row in rows], [blocked])


if __name__ == '__main__':
    unittest.main()
