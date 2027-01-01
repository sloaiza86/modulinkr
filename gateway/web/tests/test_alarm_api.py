"""Comprueba la delegación administrativa y el contrato público de las alarmas."""
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_user_management_api import Manager

import alarm_api
from cloud_client import CloudError


ORIGIN = 'https://gateway.test'
HEADERS = {'origin': ORIGIN, 'x-modulinkr-csrf': 'synthetic-csrf'}
ROOT = '/api/alarms'
EPISODE = 'a' * 32
RULE = {'name': 'Temperatura del proceso', 'condition': {'kind': 'gateway_offline'}, 'recipient_ids': ['fixture-user']}
PREVIEW = {'name': 'Temperatura del proceso', 'condition': {'kind': 'gateway_offline'}, 'notify_recovery': True}
OPTIONS = {'nodes': [], 'channels': [], 'components': [], 'certificates': [], 'resources': ['server_memory'],
           'recipients': [{'id': 'fixture-user', 'name': 'Operador'}]}


class AlarmApiTests(unittest.TestCase):
    def setUp(self):
        self.manager = Manager()
        self.manager.item.access = {'canManage': True}
        app = FastAPI()
        app.include_router(alarm_api.router_for(lambda: self.manager))
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))
        self.client.cookies.set('modulinkr_s', 'synthetic-session')
        self.cloud = self.enterContext(patch.object(alarm_api.cloud_runtime, 'request'))

    def test_current_administrator_only(self):
        self.manager.item.access = {'canManage': False}
        for path in (ROOT, ROOT + '/options', ROOT + '/episodes/' + EPISODE):
            self.assertEqual(self.client.get(path).json(), {'detail': 'alarm_administrator_required'})
        self.assertEqual(self.client.post(ROOT + '/rules', json=RULE, headers=HEADERS).status_code, 403)
        self.assertEqual(self.client.post(ROOT + '/preview', json=PREVIEW, headers=HEADERS).status_code, 403)
        self.manager.item.access = {'canManage': True}
        self.manager.remove('synthetic-session')
        self.assertEqual(self.client.get(ROOT).status_code, 401)
        self.assertEqual(self.client.post(ROOT + '/preview', json=PREVIEW, headers=HEADERS).status_code, 401)
        self.cloud.assert_not_called()

    def test_options_by_session_only_and_no_cache_or_email(self):
        self.cloud.return_value = dict(OPTIONS, recipients=[dict(OPTIONS['recipients'][0], email='hidden@example.invalid')],
                                       extra='secret_fixture')
        response = self.client.get(ROOT + '/options', headers={'authorization': 'Bearer supplied-by-browser'})
        self.assertEqual(response.json(), OPTIONS)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.cloud.assert_called_once_with('GET', 'alarms/options', body=None, bearer='synthetic-human-token', timeout=25)

    def test_rule_writes_require_origin_csrf_bounded_json_and_current_session(self):
        path = ROOT + '/rules'
        for headers in ({}, dict(HEADERS, origin='https://elsewhere.test'),
                        HEADERS | {'x-modulinkr-csrf': 'wrong'}, HEADERS | {'sec-fetch-site': 'cross-site'}):
            self.assertEqual(self.client.post(path, headers=headers, json=RULE).status_code, 403)
        self.assertEqual(self.client.post(path, headers=HEADERS, json=RULE | {'email': 'operator@example.invalid'}).status_code, 400)
        self.assertEqual(self.client.post(path, headers=HEADERS, json=RULE | {'name': 'a' * 4096}).status_code, 413)
        nonfinite = '{"name":"x","condition":{"kind":"measurement_high","threshold":1e500},"recipient_ids":["fixture-user"]}'
        response = self.client.post(path, headers=HEADERS | {'content-type': 'application/json'}, content=nonfinite)
        self.assertEqual(response.status_code, 400)
        self.cloud.assert_not_called()
        approved = dict(RULE, id='b' * 32, revision=1)
        self.cloud.return_value = dict(approved, password='secret_fixture')
        self.assertEqual(self.client.post(path, headers=HEADERS, json=RULE).json(), approved)
        self.cloud.assert_called_once_with('POST', 'alarms/rules', body=RULE, bearer='synthetic-human-token', timeout=25)

    def test_preview_forwards_only_the_draft_with_the_administrative_session(self):
        path = ROOT + '/preview'
        self.assertEqual(self.client.post(path, json=PREVIEW).status_code, 403)
        self.assertEqual(self.client.post(path, json=PREVIEW, headers={**HEADERS, 'x-modulinkr-csrf': 'wrong'}).status_code, 403)
        self.assertEqual(self.client.post(path + '?target=other', json=PREVIEW, headers=HEADERS).status_code, 400)
        self.assertEqual(self.client.post(path, json=PREVIEW | {'name': 'x' * 4096}, headers=HEADERS).status_code, 413)
        for body in (PREVIEW | {'recipient_ids': ['fixture-user']}, PREVIEW | {'notify_recovery': 'false'}):
            self.assertEqual(self.client.post(path, json=body, headers=HEADERS).status_code, 400)
        self.cloud.assert_not_called()

        opened = {'subject': 'Alarma activa', 'body': 'Referencia DEMO-001'}
        recovered = {'subject': 'Alarma recuperada', 'body': 'Referencia DEMO-001'}
        self.cloud.return_value = dict(opened=dict(opened, recipient='private@example.invalid'),
                                       recovered=recovered, smtp='internal')
        preview = self.client.post(path, json=PREVIEW, headers=HEADERS)
        self.assertEqual(preview.json(), {'opened': opened, 'recovered': recovered})
        self.assertEqual(preview.headers['cache-control'], 'no-store')
        self.cloud.assert_called_once_with('POST', 'alarms/preview', body=PREVIEW,
                                          bearer='synthetic-human-token', timeout=25)

        self.cloud.return_value = {'opened': opened, 'recovered': None}
        self.assertEqual(self.client.post(path, json=PREVIEW | {'notify_recovery': False}, headers=HEADERS).json(),
                         {'opened': opened, 'recovered': None})

    def test_reads_reject_query_strings_bad_identifiers_and_cross_origin(self):
        for path in (ROOT + '?deployment=other', ROOT + '/episodes/invalid'):
            self.assertEqual(self.client.get(path).status_code, 400)
        self.assertEqual(self.client.get(ROOT, headers={'sec-fetch-site': 'cross-site'}).status_code, 403)
        self.cloud.assert_not_called()

    def test_snapshot_exposes_delivery_counts_for_active_and_historical_episodes(self):
        active = {'id': EPISODE, 'condition': {'kind': 'gateway_offline'}, 'delivery_counts': {}}
        history = {**active, 'id': 'b' * 32, 'delivery_counts': {'accepted': 2, 'failed': 1}}
        summary = {'rules': [], 'active': [active], 'history': [history], 'smtp_state': 'configured'}
        self.cloud.return_value = dict(summary, history=[dict(history, delivery_counts={
            **history['delivery_counts'], 'internal': 'fixture@example.invalid'})])
        self.assertEqual(self.client.get(ROOT).json(), summary)

    def test_episode_strips_internal_metadata_and_preserves_stable_vm_errors(self):
        path = ROOT + '/episodes/' + EPISODE
        attempt = {'recipient_id': 'fixture-user', 'transition': 'opened', 'state': 'accepted'}
        detail = {'id': EPISODE, 'condition': {'kind': 'gateway_offline'},
                  'delivery_counts': {'accepted': 1}, 'deliveries': [attempt]}
        self.cloud.return_value = dict(detail, deliveries=[dict(attempt, delivery_email='private@example.invalid')])
        self.assertEqual(self.client.get(path).json(), detail)
        self.cloud.assert_called_once_with('GET', 'alarms/episodes/' + EPISODE, body=None,
                                          bearer='synthetic-human-token', timeout=25)
        self.cloud.side_effect = CloudError('alarm_episode_missing', 404)
        reply = self.client.get(path)
        self.assertEqual(reply.status_code, 404)
        self.assertEqual(reply.json(), {'detail': 'alarm_episode_missing'})
