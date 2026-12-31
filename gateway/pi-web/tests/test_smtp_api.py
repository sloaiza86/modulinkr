"""Comprueba el control de acceso del proxy SMTP y la separación de las credenciales."""
import unittest
from unittest.mock import patch

from test_user_management_api import Manager
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cloud_client import CloudError
import smtp_api


ORIGIN = 'https://gateway.test'
HEADERS = {'origin': ORIGIN, 'x-modulinkr-csrf': 'synthetic-csrf'}
SETTINGS = {'host': 'smtp.example.test', 'port': 587, 'security': 'starttls', 'sender_address': 'alerts@example.test',
            'sender_name': 'Gateway', 'username': 'alerts', 'password_configured': True}
SNAPSHOT = {'revision': 4, 'state': 'configured', 'settings': SETTINGS}
PASSWORD = 'synthetic-fixture-password'


class SmtpApiTests(unittest.TestCase):
    def setUp(self):
        self.manager = Manager()
        self.manager.item.access = {'canManage': True}
        app = FastAPI()
        app.include_router(smtp_api.router_for(lambda: self.manager))
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))
        self.client.cookies.set('modulinkr_s', 'synthetic-session')
        self.cloud = self.enterContext(patch.object(smtp_api.cloud_runtime, 'request', return_value=SNAPSHOT))

    def test_only_administrators_can_read_save_and_send(self):
        self.manager.item.access = {'canManage': False, 'permissions': ['gateway.configure']}
        responses = [self.client.get('/api/smtp'), self.client.post('/api/smtp', headers=HEADERS, json={}),
                     self.client.post('/api/smtp/test', headers=HEADERS, json={})]
        self.assertEqual([response.status_code for response in responses], [403, 403, 403])
        self.assertEqual({response.json()['detail'] for response in responses}, {'smtp_administrator_required'})
        self.cloud.assert_not_called()

    def test_mutations_require_same_origin_csrf_and_a_current_session(self):
        for headers in ({}, dict(HEADERS, origin='https://other.test'),
                        dict(HEADERS, **{'x-modulinkr-csrf': 'wrong'}),
                        dict(HEADERS, **{'sec-fetch-site': 'cross-site'})):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.post('/api/smtp', headers=headers, json={}).status_code, 403)
        with patch.object(self.manager, 'is_current', return_value=False):
            self.assertEqual(self.client.post('/api/smtp/test', headers=HEADERS, json={}).status_code, 401)
        self.cloud.assert_not_called()

    def test_only_the_settings_save_can_forward_the_write_only_password(self):
        body = {key: value for key, value in SETTINGS.items() if key != 'password_configured'}
        body.update(revision=3, password=PASSWORD)
        self.cloud.return_value = dict(SNAPSHOT, password=PASSWORD, settings=dict(SETTINGS, password=PASSWORD))
        headers = dict(HEADERS, authorization='Bearer synthetic-browser-value')
        reply = self.client.post('/api/smtp', headers=headers, json=body)
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json(), SNAPSHOT)
        self.assertEqual(reply.headers['cache-control'], 'no-store')
        self.cloud.assert_called_once_with('POST', 'smtp', body=body, bearer='synthetic-human-token', timeout=25)
        self.assertEqual(self.client.get('/api/smtp').json(), SNAPSHOT)
        self.cloud.assert_called_with('GET', 'smtp', body=None, bearer='synthetic-human-token', timeout=25)
        self.cloud.reset_mock()
        reply = self.client.post('/api/smtp/test', headers=HEADERS, json={'password': PASSWORD})
        self.assertEqual(reply.status_code, 400)
        self.assertNotIn(PASSWORD, reply.text)
        self.cloud.assert_not_called()

    def test_invalid_and_unbounded_payloads_never_reach_the_vm(self):
        oversized = self.client.post('/api/smtp', headers=HEADERS, json={'password': 'x' * smtp_api.MAX_REQUEST_BYTES})
        malformed = self.client.post('/api/smtp', headers=dict(HEADERS, **{'content-type': 'application/json'}), content='{"password":')
        self.assertEqual(oversized.status_code, 413)
        self.assertEqual(malformed.status_code, 400)
        self.assertEqual(self.client.post('/api/smtp', headers=HEADERS, content='raw').status_code, 415)
        self.cloud.assert_not_called()

    def test_test_status_means_smtp_server_acceptance_and_errors_keep_only_codes(self):
        test = {'revision': 4, 'request_id': 'a' * 32, 'recipient': 'recipient@example.test'}
        self.cloud.return_value = {'state': 'accepted', 'provider_reply': PASSWORD}
        self.assertEqual(self.client.post('/api/smtp/test', headers=HEADERS, json=test).json(), {'state': 'accepted'})
        self.cloud.assert_called_once_with('POST', 'smtp/test', body=test, bearer='synthetic-human-token', timeout=25)
        self.cloud.side_effect = CloudError('smtp_revision_conflict', 409)
        reply = self.client.post('/api/smtp/test', headers=HEADERS, json=test)
        self.assertEqual(reply.status_code, 409)
        self.assertEqual(reply.json(), {'detail': 'smtp_revision_conflict'})

    def test_bad_snapshot_types_do_not_expose_upstream_data(self):
        self.cloud.return_value = dict(SNAPSHOT, settings=dict(SETTINGS, host={'password': PASSWORD}))
        reply = self.client.get('/api/smtp')
        self.assertEqual(reply.status_code, 503)
        self.assertEqual(reply.json(), {'detail': 'smtp_response_invalid'})


if __name__ == '__main__':
    unittest.main()
