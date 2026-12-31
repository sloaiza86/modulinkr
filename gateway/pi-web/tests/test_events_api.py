"""Comprueba filtros físicos, paginación y persistencia de eventos USB."""
import json
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent/'pi-service')]
import eventsapi
import operational_events as events


class EventApiTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = str(Path(temporary.name)/'buffer.db')
        self.conn = sqlite3.connect(self.path)
        self.addCleanup(self.conn.close)
        self.conn.execute('CREATE TABLE identity_bindings(origin INTEGER PRIMARY KEY,uid TEXT)')
        self.conn.execute("INSERT INTO identity_bindings VALUES(7,'000000000007')")
        events.initialize(self.conn)
        events.initialize_history_indexes(self.conn)
        self.conn.commit()
        for target in (patch.object(eventsapi.netstatus, 'DB_PATH', self.path), patch.object(eventsapi, '_cloud', side_effect=OSError('offline'))):
            target.start(); self.addCleanup(target.stop)
        app = FastAPI()
        app.include_router(eventsapi.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def record(self, number, **options):
        events.append(self.conn, 'write.state', origin=7, occurred_at=1234.1234567,
            event_id=f'{number:032x}', data=dict(action_key='reset', device=2, state='confirmed'), **options)
        self.conn.commit()

    def test_pages_with_equal_times_neither_skip_nor_repeat_events(self):
        for number in range(1, 126):
            self.record(number)
        identifiers, cursor = [], None
        for expected in (50, 50, 25):
            page = self.client.get('/api/logs', params=dict(limit=50, **({'before': cursor} if cursor else {}))).json()
            self.assertFalse(page['cloud_available'])
            self.assertEqual(len(page['events']), expected)
            identifiers.extend(row['event_id'] for row in page['events'])
            cursor = page['next_cursor']
        self.assertIsNone(cursor)
        self.assertEqual(len(set(identifiers)), 125)

    def test_write_family_is_filtered_before_pagination_and_forwarded_to_cloud(self):
        self.record(1)
        for number in range(2,70):
            events.append(self.conn, 'node.boot.observed', origin=7, occurred_at=1235,
                event_id=f'{number:032x}', data={})
        self.conn.commit()
        with patch.object(eventsapi, '_cloud', return_value=[]) as cloud:
            page=self.client.get('/api/logs?origin=7&family=writes&limit=1').json()
            self.assertEqual([row['event_id'] for row in page['events']],[f'{1:032x}'])
            self.assertFalse(page['has_more'])
            self.assertEqual(cloud.call_args.args[0]['family'],'writes')
        self.assertEqual(self.client.get('/api/logs?family=unknown').status_code,400)

    def test_action_device_and_physical_identity_are_all_filtered(self):
        self.record(1)
        self.record(2, device_uid='000000000008')
        page = self.client.get('/api/logs?origin=7&action=reset&device=2').json()
        self.assertEqual([row['event_id'] for row in page['events']], [f'{1:032x}'])
        self.assertEqual(self.client.get('/api/logs?origin=7&action=reset&device=1').json()['events'], [])
        self.assertEqual(self.client.get('/api/logs?uid=000000000008').json()['events'][0]['event_id'], f'{2:032x}')

    def test_usb_retry_is_idempotent_and_never_accepts_configuration(self):
        body = dict(request_id='1'*32, code='node.config.usb.applied', origin=7,
                    device_uid='000000000007', data=dict(state='applied', config_hash='a'*64))
        self.assertEqual(self.client.post('/api/logs/usb', json=body).status_code, 403)
        for _ in range(2):
            self.assertEqual(self.client.post('/api/logs/usb', json=body, headers={'X-Modulinkr-Events':'1'}).status_code, 200)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM operational_events').fetchone()[0], 1)
        body['data']['config'] = dict(password='test-secret')
        self.assertEqual(self.client.post('/api/logs/usb', json=body, headers={'X-Modulinkr-Events':'1'}).status_code, 400)

    def config_stage(self, phase, state=None, uid='000000000007', origin=7, **fields):
        data=dict(operation_id='1'*32,config_hash='a'*64,kind='node',state=state or phase)
        data.update(fields)
        return self.client.post('/api/logs/usb', headers={'X-Modulinkr-Events':'1'},
            json=dict(request_id=uuid.uuid4().hex,code='node.config.usb.'+phase,
                      origin=origin,device_uid=uid,data=data))

    def test_usb_stages_survive_a_new_request_id_and_do_not_rewrite_history(self):
        for phase in ('requested','saved','confirmed'):
            first=self.config_stage(phase)
            retry=self.config_stage(phase)
            self.assertEqual(first.status_code,200,first.text)
            self.assertEqual(retry.json(),first.json())
        self.assertEqual(self.conn.execute('SELECT count(*) FROM operational_events').fetchone()[0],3)
        # Una solicitud reabierta obtiene la misma vinculación aunque cambie el alias en el inventario.
        self.conn.execute("UPDATE identity_bindings SET uid='000000000008' WHERE origin=7")
        self.conn.commit()
        self.assertEqual(self.config_stage('confirmed',uid='000000000008').status_code,409)
        self.assertEqual(self.client.get('/api/logs?uid=000000000007').json()['events'][0]['data']['state'],'confirmed')

    def test_usb_reports_require_the_original_uid_origin_and_config_hash(self):
        self.assertEqual(self.config_stage('confirmed').status_code,409)
        self.assertEqual(self.config_stage('requested').status_code,200)
        for changed in (dict(uid='000000000008'),dict(origin=8),dict(config_hash='b'*64)):
            for phase in ('requested','saved','confirmed','reverted','failed'):
                with self.subTest(phase=phase,changed=changed):
                    self.assertEqual(self.config_stage(phase,**changed).status_code,409)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM operational_events').fetchone()[0],1)

    def test_usb_unconfirmed_and_reverted_reports_preserve_the_reason_codes(self):
        self.assertEqual(self.config_stage('requested').status_code,200)
        self.assertEqual(self.config_stage('failed',state='unconfirmed',reason_code='confirmation_unavailable').status_code,200)
        self.assertEqual(self.config_stage('reverted',reason_code='trial_timeout').status_code,200)
        retry=self.config_stage('reverted',reason_code='trial_timeout')
        self.assertEqual(retry.status_code,200)
        changed=self.config_stage('reverted',reason_code='different_reason')
        self.assertEqual(changed.status_code,409)
        rows=self.client.get('/api/logs?uid=000000000007').json()['events']
        self.assertEqual({r['data']['state']:r['data'].get('reason') for r in rows},
                         {'requested':None,'unconfirmed':'confirmation_unavailable','reverted':'trial_timeout'})

    def test_usb_tracked_reports_reject_invalid_fields(self):
        for changed in (dict(operation_id='not-an-operation'),dict(operation_id='B'*32),
                        dict(uid='000000000000'),dict(origin=255),dict(config_hash='x'*64),
                        dict(state='saved'),dict(version='0.0.113')):
            with self.subTest(changed=changed):
                self.assertEqual(self.config_stage('requested',**changed).status_code,400)
        self.assertEqual(self.config_stage('requested').status_code,200)
        for reason in ('has a space','Mixed_case','x'*49,{'secret':'hidden'},None):
            with self.subTest(reason=reason):
                self.assertEqual(self.config_stage('failed',reason_code=reason).status_code,400)

    def test_legacy_config_failures_keep_the_existing_request_identifier(self):
        identifier=uuid.uuid4()
        body=dict(request_id=str(identifier), code='node.config.usb.failed', origin=7, device_uid='000000000007',
                  data=dict(operation_id=str(uuid.uuid4()),state='unconfirmed',config_hash='a'*64,kind='node'))
        response=self.client.post('/api/logs/usb',json=body,headers={'X-Modulinkr-Events':'1'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['event_id'],identifier.hex)

    def test_invalid_cursors_are_rejected(self):
        for cursor in ('nan,'+'1'*32, '1,invalid', '-1,'+'1'*32):
            self.assertEqual(self.client.get('/api/logs', params={'before':cursor}).status_code, 400)

    def test_reused_action_identifier_does_not_mix_different_definitions(self):
        for identifier, fingerprint in ((1,'123:456'), (2,'789:456')):
            events.append(self.conn, 'write.state', origin=7, event_id=f'{identifier:032x}',
                data=dict(action_key='reset', device=2, action_fingerprint=fingerprint, state='confirmed'))
        self.conn.commit()
        page = self.client.get('/api/logs?origin=7&action=reset&device=2&fingerprint=123:456').json()
        self.assertEqual([row['event_id'] for row in page['events']], [f'{1:032x}'])

    def test_control_history_checks_json_after_filtering_index_candidates(self):
        for number, payload in enumerate((r'{"\u0061ction_key":"reset","device":2}',
                                          '{"name":"device","reason":"reset"}'), start=1):
            self.conn.execute('''INSERT INTO operational_events
                (event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json)
                VALUES(?,1234,1234,7,'000000000007','node.health.reported','info','gateway',?)''',
                (f'{number:032x}', payload))
        self.conn.commit()
        rows = eventsapi._local({'device_uid': '000000000007', 'action': 'reset'}, None, 10)
        self.assertEqual([r['event_id'] for r in rows], [f'{1:032x}'])

    def test_event_pages_skip_distant_history_and_unrelated_devices(self):
        with self.conn:
            self.conn.executemany('''INSERT INTO operational_events
                (event_id,occurred_at,observed_at,origin,device_uid,code,level,source,data_json)
                VALUES(?,?,0,7,'000000000007','node.health.reported','info','gateway','{}')''',
                ((f'{n:032x}', n) for n in range(5000)))
        self.record(10001)
        connect = sqlite3.connect

        def bounded(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_progress_handler(lambda: 1, 3000)
            return db

        with patch.object(sqlite3, 'connect', side_effect=bounded):
            writes = eventsapi._local({'family': 'writes'}, None, 10)
            self.assertEqual([r['event_id'] for r in writes], [f'{10001:032x}'])
            for selection in ({'family': 'writes'}, {'action': 'reset'}, {'device': 2},
                              {'family': 'writes', 'device': 2, 'action': 'reset'}):
                page = eventsapi._local({'device_uid': '000000000007', **selection}, None, 10)
                self.assertEqual([r['event_id'] for r in page], [f'{10001:032x}'])
            self.assertEqual(eventsapi._local({'device_uid': '000000000009'}, None, 10), [])
            before = eventsapi._local({}, (50, '0'*32), 3)
            self.assertEqual([r['occurred_at'] for r in before], [49, 48, 47])

    def test_real_router_requires_the_shared_session(self):
        import web_service
        from identity_fixture import manager
        current = manager()
        self.addCleanup(current.close)
        with patch.object(web_service, 'IDENTITY', current):
            with TestClient(web_service.app, base_url='https://gateway.example') as client:
                self.assertEqual(client.get('/api/logs').status_code, 401)
                self.assertEqual(client.post('/api/logs/usb', json={}, headers={'origin': 'https://gateway.example'}).status_code, 401)


if __name__ == '__main__':
    unittest.main()
