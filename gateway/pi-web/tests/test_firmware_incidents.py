"""Fallos, recuperación e historial de campañas con API y SQLite temporales."""
import ast
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import sqlite3
import struct
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_firmware_campaigns as fixtures
import firmware_incidents as incidents
import firmware_schedule as schedule
import firmware_network as network
import firmware_network_wire as wire
import supervision

UIDS,WEB=fixtures.UIDS,fixtures.WEB

class IncidentTests(unittest.TestCase):
    setUp = fixtures.CampaignApiTests.setUp
    create = fixtures.CampaignApiTests.create

    def prepare(self):
        self.now = time.time()
        result = self.create(timezone='UTC',start_time='00:00',end_time='23:59',
                             starts_at='2026-01-01T00:00:00Z',max_windows=None)
        self.assertEqual(result.status_code,201,result.text)
        self.cid = result.json()['campaign_id']
        self.conn = self.buffer.conn
        self.conn.execute("UPDATE firmware_campaigns SET state='scheduled',created_at=? WHERE campaign_id=?",(self.now-400,self.cid))
        self.conn.execute("INSERT OR REPLACE INTO firmware_campaign_runtime VALUES('scheduler',?)",(self.now,))
        self.conn.commit()

    def request(self, state='pending', attempts=3, sent=None, op=1, via='lora'):
        self.conn.execute('''INSERT INTO firmware_network_requests
            (campaign_id,device_uid,op,body,via,path_json,expires,sent_at,attempts,state)
            VALUES(?,?,?,X'',?,'[255,1]',?,?,?,?)''',
            (self.cid,UIDS[0],op,via,self.now+600,self.now-40 if sent is None else sent,attempts,state))

    def history(self):
        return incidents.history(self.conn,self.cid)

    def test_live_poll_accepts_a_heartbeat_written_during_observation(self):
        self.prepare()
        self.conn.execute("UPDATE firmware_campaign_runtime SET updated_at=? WHERE key='scheduler'", (self.now+0.5,))
        timestamps = iter((self.now, self.now+1))
        with patch.object(incidents.time, 'time', side_effect=lambda: next(timestamps, self.now+1)):
            incidents.poll(self.conn)
        self.assertNotIn('coordinator_unavailable', [item['code'] for item in self.history()])

    def draft(self, **settings):
        response = self.create(**{'max_windows': None, **settings})
        self.assertEqual(response.status_code, 201, response.text)
        self.conn = self.buffer.conn
        self.cid = response.json()['campaign_id']
        return response.json()

    def heartbeat(self, key):
        with self.conn:
            self.conn.execute('INSERT OR REPLACE INTO firmware_campaign_runtime VALUES(?,?)', (key, time.time()))

    def reject_activation(self, action, expected_error, incident_code, phase):
        path = '/api/firmware/campaigns/' + self.cid
        before = self.client.get(path).json()
        for _ in range(2):
            response = self.client.post(path + '/' + action)
            self.assertEqual((response.status_code, response.json()), (409, {'code': expected_error}))
        after = self.client.get(path).json()
        for field in ('state', 'updated_at', 'targets'):
            self.assertEqual(after[field], before[field])
        active = [row for row in after['incidents'] if row['resolved_at'] is None]
        self.assertEqual([(row['code'], row['phase'], row['device_uid'], row['retryable']) for row in active],
                         [(incident_code, phase, '', False)])
        for table in ('firmware_campaign_jobs', 'firmware_network_requests', 'fw_bcast'):
            self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], 0)
        return active[0]['incident_id']

    def test_start_keeps_image_failure_until_verified_and_commits_recovery_with_activation(self):
        draft = self.draft()
        self.heartbeat('scheduler')
        path = self.root / 'images' / (draft['image']['image_id'] + '.bin')
        url = '/api/firmware/campaigns/' + self.cid + '/start'
        with patch.object(fixtures.api.ImageStore, 'verify', side_effect=PermissionError()), self.assertLogs(fixtures.api.LOG, level='ERROR'):
            response = self.client.post(url)
        self.assertEqual((response.status_code, response.json()), (503, {'code': 'campaign_storage_unavailable'}))
        self.assertEqual(self.history()[0]['code'], 'image_unavailable')
        path.unlink()
        self.reject_activation('start', 'campaign_image_unavailable', 'image_unavailable', 'preparation')
        path.symlink_to(self.image)
        self.reject_activation('start', 'campaign_image_storage_invalid', 'image_unavailable', 'preparation')
        path.unlink()
        path.write_bytes(bytes(draft['image']['image_size']))
        self.reject_activation('start', 'campaign_image_integrity_failed', 'image_integrity_failed', 'preparation')
        path.write_bytes(self.image.read_bytes())
        with self.conn:
            self.conn.execute("UPDATE firmware_campaign_images SET version='0.0.90+010203040506'")
        identifier = self.reject_activation('start', 'campaign_image_version_changed', 'campaign_image_version_changed', 'preparation')
        with self.conn:
            self.conn.execute('UPDATE firmware_campaign_images SET version=?', (draft['image']['version'],))
            self.conn.execute("""CREATE TRIGGER reject_scheduling BEFORE INSERT ON operational_events
                WHEN NEW.code='firmware.campaign.scheduled' BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertLogs(fixtures.api.LOG, level='ERROR'):
            self.assertEqual(self.client.post(url).status_code, 503)
        self.assertEqual(self.conn.execute('SELECT state FROM firmware_campaigns').fetchone()[0], 'draft')
        self.assertEqual([i['incident_id'] for i in self.history() if i['resolved_at'] is None], [identifier])
        with self.conn:
            self.conn.execute('DROP TRIGGER reject_scheduling')
        result = self.client.post(url)
        self.assertEqual((result.status_code, result.json()['state']), (200, 'scheduled'))
        self.assertEqual([i['resolution'] for i in self.history()], ['recovered'] * 3)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM operational_events WHERE code='firmware.campaign.incident'").fetchone()[0], 3)

    def test_start_and_resume_record_the_actual_scheduler_or_exclusive_radio_blocker(self):
        self.draft(radio_mode='firmware_only', measurement_policy='pause_sampling')
        self.reject_activation('start', 'campaign_executor_unavailable', 'campaign_executor_unavailable', 'scheduling')
        self.heartbeat('scheduler')
        self.reject_activation('start', 'radio_maintenance_unavailable', 'radio_maintenance_unavailable', 'scheduling')
        self.heartbeat('network_executor')
        path = '/api/firmware/campaigns/' + self.cid
        self.assertEqual(self.client.post(path + '/start').status_code, 200)
        with self.conn:
            self.conn.execute("DELETE FROM firmware_campaign_runtime WHERE key='scheduler'")
        self.assertEqual(self.client.post(path + '/pause').status_code, 200)
        self.reject_activation('resume', 'campaign_executor_unavailable', 'campaign_executor_unavailable', 'scheduling')
        with self.conn:
            incidents.record(self.conn, self.cid, '', 'coordinator_unavailable', 'scheduling', time.time())
        self.heartbeat('scheduler')
        resumed = self.client.post(path + '/resume')
        self.assertEqual((resumed.status_code, resumed.json()['state']), (200, 'scheduled'))
        self.assertEqual([i['code'] for i in self.history() if i['resolved_at'] is None], ['coordinator_unavailable'])
        self.assertEqual(sum(i['resolution'] == 'recovered' for i in self.history()), 3)

    def test_deadline_and_competing_campaign_rejections_stay_with_their_own_drafts(self):
        self.draft(max_windows=1, starts_at='2000-01-01T00:00:00Z')
        self.heartbeat('scheduler')
        self.reject_activation('start', 'campaign_deadline_reached', 'deadline_reached', 'scheduling')
        self.draft(request_id='b' * 32)
        other_path = '/api/firmware/campaigns/' + self.cid
        self.assertEqual(self.client.post(other_path + '/start').status_code, 200)
        self.assertEqual(self.client.post(other_path + '/pause').status_code, 200)
        self.draft(request_id='c' * 32)
        self.reject_activation('start', 'campaign_network_busy', 'campaign_network_busy', 'scheduling')
        self.assertEqual(self.client.get(other_path).json()['incidents'], [])
        self.assertEqual(self.client.post(other_path + '/cancel').status_code, 200)
        self.assertEqual(self.client.post('/api/firmware/campaigns/' + self.cid + '/start').status_code, 200)
        self.assertEqual([i['resolution'] for i in self.history()], ['recovered'])

    def test_no_response_is_not_an_incompatibility_claim_and_notifies_once_across_restart(self):
        self.prepare()
        self.request()
        for advance in (0,5,10):
            incidents.poll(self.conn,now=self.now+advance)
        self.assertEqual([item['code'] for item in self.history()],['node_no_response'])
        self.assertEqual(self.conn.execute('SELECT state FROM firmware_campaigns').fetchone()[0],'scheduled')
        notices=supervision.Notifications(self.root/'notifications.json')
        notices.operations(self.conn,self.now)
        notices.operations(self.conn,self.now+5)
        notices.save(self.now+5)
        notices=supervision.Notifications(notices.path)
        notices.operations(self.conn,self.now+10)
        opened=[item for item in notices.data['events'] if item['key'].startswith('firmware.incident.')]
        self.assertEqual(len(opened),1)
        self.assertEqual(opened[0]['id'],self.history()[0]['incident_id'])
        self.assertIn('campaign='+self.cid,opened[0]['href'])
        self.assertIn('causa no está confirmada',opened[0]['detail'])
        self.assertNotIn('incompatible',opened[0]['detail'])
        self.conn.commit()
        data=self.client.get('/api/firmware/campaigns/'+self.cid).json()
        self.assertEqual(data['latest_incident']['code'],'node_no_response')
        self.assertIs(data['targets'][0]['latest_incident']['retryable'],True)

    def test_recovery_keeps_history_and_a_new_episode_gets_its_own_notification(self):
        self.prepare()
        first=incidents.record(self.conn,self.cid,UIDS[0],'node_no_response','preparation',self.now)
        notices=supervision.Notifications(self.root/'notifications.json')
        notices.operations(self.conn,self.now)
        incidents.command_result(self.conn,self.cid,UIDS[0],1,0,self.now+10)
        incidents.record(self.conn,self.cid,UIDS[0],'node_no_response','preparation',self.now+20,evidence_at=self.now)
        self.assertEqual(len(self.history()),1)
        notices.operations(self.conn,self.now+20)
        self.assertEqual(len(notices.data['active']),0)
        self.assertEqual(self.history()[0]['resolution'],'recovered')
        second=incidents.record(self.conn,self.cid,UIDS[0],'node_no_response','preparation',self.now+30)
        self.assertNotEqual(first,second)
        notices.operations(self.conn,self.now+30)
        notices.operations(self.conn,self.now+35)
        self.assertEqual(len(notices.data['events']),2)
        self.assertEqual(len(self.history()),2)

    def test_all_report_causes_and_command_rejections_are_localized(self):
        self.prepare()
        catalog=json.loads((WEB/'static/locales/firmware-incidents.es.json').read_text())
        fallback = supervision.firmware_attempts.catalog()['reasons']
        self.assertTrue(catalog['reasons'].keys() <= incidents.CODES)
        for code in incidents.CODES:
            with self.subTest(code=code):
                reason = catalog['reasons'].get(code) or fallback.get(code)
                self.assertTrue(reason and reason.get('title') and reason.get('detail'))
        self.assertEqual(set(incidents.CAUSE_CODES),set(range(20))-{0,5,15})
        for phase in range(1,5):
            for cause in range(20):
                with self.subTest(phase=phase,cause=cause):
                    before=len(self.history())
                    incidents.report(self.conn,self.cid,UIDS[0],phase,cause,self.now+cause+phase*100)
                    self.assertEqual(len(self.history()),before+int(cause not in (0,5,15)))
        for status,code in {1:'node_rejected',2:'node_busy',3:'node_storage_failed',4:'image_missing',5:'node_capacity_exhausted',6:'authorization_expired'}.items():
            incidents.command_result(self.conn,self.cid,UIDS[1],1,status,self.now+1000+status)
            self.assertTrue(any(item['code']==code and item['device_uid']==UIDS[1] for item in self.history()))
        incidents.command_result(self.conn,self.cid,UIDS[1],1,0,self.now+1100)
        self.assertFalse(any(item['resolved_at'] is None and item['device_uid']==UIDS[1] for item in self.history()))
        incidents.report(self.conn,self.cid,UIDS[1],4,255,self.now+1200)
        self.assertEqual(self.history()[0]['code'],'unknown_failure')

    def test_no_error_outside_schedule_when_paused_or_before_an_unsent_order(self):
        self.prepare()
        self.request(attempts=0,sent=0)
        incidents.poll(self.conn,now=self.now)
        self.assertEqual(self.history(),[])
        self.conn.execute("UPDATE firmware_campaigns SET state='paused'")
        self.conn.execute("UPDATE firmware_network_requests SET attempts=20,sent_at=?",(self.now-50,))
        incidents.poll(self.conn,now=self.now+100)
        self.assertEqual(self.history(),[])
        self.conn.execute("UPDATE firmware_campaigns SET state='scheduled',settings_json=json_set(settings_json,'$.start_time','23:57','$.end_time','23:58')")
        incidents.poll(self.conn,now=schedule.instant('2026-11-07T12:00:00Z').timestamp())
        self.assertEqual(self.history(),[])

    def test_detects_clock_transport_identity_image_and_coordinator_problems(self):
        self.prepare()
        self.request(attempts=0,sent=0)
        service=SimpleNamespace(ser=None,mqtt=None,_clock_ok=lambda:False)
        incidents.poll(self.conn,now=self.now,service=service)
        self.assertEqual(self.history()[0]['code'],'clock_unsynchronized')
        service._clock_ok=lambda:True
        incidents.poll(self.conn,now=self.now+1,service=service)
        self.assertEqual(self.history()[0]['code'],'radio_unavailable')
        self.assertFalse(any(i['code']=='node_no_response' for i in self.history()))
        self.conn.execute("UPDATE firmware_network_requests SET via='nbiot'")
        incidents.poll(self.conn,now=self.now+2,service=service)
        self.assertEqual(self.history()[0]['code'],'broker_unavailable')
        self.conn.execute('UPDATE identity_bindings SET conflict=1 WHERE origin=1')
        incidents.poll(self.conn,now=self.now+3)
        self.assertEqual(self.history()[0]['code'],'identity_blocked')
        self.conn.execute("UPDATE firmware_campaign_runtime SET updated_at=0 WHERE key='scheduler'")
        incidents.poll(self.conn,directory=self.root/'missing',now=self.now+4)
        self.assertTrue({'image_unavailable','coordinator_unavailable'}.issubset({i['code'] for i in self.history()}))

    def test_image_hash_check_is_cached_and_invalidated_when_content_changes(self):
        self.prepare()
        directory=self.root/'images'
        image_id,size=self.conn.execute('SELECT image_id,image_size FROM firmware_campaign_images').fetchone()
        incidents._images.clear()
        with patch.object(incidents.hashlib,'sha256',wraps=hashlib.sha256) as digest:
            self.assertIsNone(incidents.image_error(directory,image_id,size))
            self.assertIsNone(incidents.image_error(directory,image_id,size))
            self.assertEqual(digest.call_count,1)
            (directory/(image_id+'.bin')).chmod(0o600)
            (directory/(image_id+'.bin')).write_bytes(bytes(size))
            self.assertEqual(incidents.image_error(directory,image_id,size),'image_integrity_failed')
            self.assertEqual(digest.call_count,2)

    def test_report_replay_is_consumed_once_and_cannot_resolve_a_newer_incident(self):
        self.prepare()
        self.conn.execute("INSERT INTO fw_bcast(xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts,updated_ts,target) SELECT 1,'image',version,image_size,image_id,128,10,'failed',?,?,1 FROM firmware_campaign_images",(self.now-100,self.now))
        bid=self.conn.execute('SELECT id FROM fw_bcast').fetchone()[0]
        self.conn.execute('INSERT INTO firmware_campaign_jobs VALUES(?,?,?)',(self.cid,UIDS[0],bid))
        for index,(phase,cause) in enumerate(((2,2),(2,15))):
            self.conn.execute("INSERT INTO fw_event(bcast_id,origin,ts,source,kind,report_id,phase,cause) VALUES(?,1,?,'node','report',?,?,?)",(bid,self.now-50+index,index+1,phase,cause))
        incidents.ingest_reports(self.conn)
        self.assertEqual(len(self.history()),1)
        self.assertEqual(self.history()[0]['resolution'],'recovered')
        incidents.record(self.conn,self.cid,UIDS[0],'hash_mismatch','verification',self.now)
        incidents.ingest_reports(self.conn)
        self.assertEqual(len(self.history()),2)
        self.assertIsNone(self.history()[0]['resolved_at'])

    def test_expiry_notifies_once_and_does_not_claim_recovery(self):
        self.prepare()
        incidents.record(self.conn,self.cid,UIDS[0],'node_no_response','preparation',self.now)
        schedule.notice(self.conn,self.cid,'expired',self.now+100)
        notices=supervision.Notifications(self.root/'notifications.json')
        notices.operations(self.conn,self.now+100)
        notices.operations(self.conn,self.now+105)
        self.assertTrue(all(i['resolution']=='campaign_closed' for i in self.history()))
        self.assertEqual(len(notices.data['events']),2)
        self.assertFalse(any(e['key'].startswith('firmware.campaign.') for e in notices.data['events']))

    def test_observer_uses_a_separate_writer_and_notification_projection_is_read_only(self):
        self.prepare()
        self.request()
        self.conn.commit()
        incidents.observe_database(self.database,self.now)
        with sqlite3.connect(self.database.as_uri()+'?mode=ro',uri=True) as reader:
            notices=supervision.Notifications(self.root/'notifications.json')
            notices.operations(reader,self.now)
        self.assertEqual(self.history()[0]['code'],'node_no_response')

    def test_authenticated_node_reports_reach_the_api_and_a_confirmed_boot_resolves_history(self):
        self.prepare()
        image_id,size=self.conn.execute('SELECT image_id,image_size FROM firmware_campaign_images').fetchone()
        self.conn.execute("INSERT INTO fw_bcast(xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts,updated_ts,target) SELECT 1,'image',version,image_size,image_id,128,10,'installing',?,?,1 FROM firmware_campaign_images",(self.now-100,self.now))
        bid=self.conn.execute('SELECT id FROM fw_bcast').fetchone()[0]
        self.conn.execute('INSERT INTO firmware_campaign_jobs VALUES(?,?,?)',(self.cid,UIDS[0],bid))
        self.conn.execute('''INSERT INTO firmware_network_jobs
            (campaign_id,device_uid,origin,selected,source_uid,source_origin,xfer,state,bitmap,via,path_json)
            VALUES(?,?,1,1,?,255,1,'installing',?,'lora','[255,1]')''',(self.cid,UIDS[0],'ffffffffffff',bytes(1)))
        key=bytes(range(16))
        service=SimpleNamespace(buf=self.buffer,sec_key=key)
        for report_id,cause in ((1,4),(2,0)):
            now=self.now+report_id
            body=bytes([wire.ACCEPTED])+struct.pack('<IIBBHH',report_id,1,4,cause,0,4)+bytes.fromhex(image_id)
            raw=wire.encode(key,'ffffffffffff',wire.REPORT|128,100,int(now+300),UIDS[0],[1,255],body)
            self.assertTrue(network.receive(service,raw,'lora',origin=1,now=now))
            self.assertTrue(network.receive(service,raw,'lora',origin=1,now=now))
            data=self.client.get('/api/firmware/campaigns/'+self.cid).json()
            self.assertEqual(data['targets'][0]['last_phase'],4)
            self.assertEqual(data['targets'][0]['last_cause'],cause)
            self.assertEqual(data['targets'][0]['failure_requires_review'],cause==4)
        self.assertEqual(len(self.history()),1)
        self.assertEqual(self.history()[0]['resolution'],'recovered')
        self.assertEqual(data['targets'][0]['state'],'confirmed')

    def test_radio_budget_deferral_is_not_mistaken_for_a_transmitted_unanswered_order(self):
        self.prepare()
        self.request(attempts=0,sent=0)
        self.conn.execute("UPDATE firmware_network_requests SET wire=X'010203'")
        service=SimpleNamespace(ser=object(),mqtt=None,sf=7,bw_khz=125,duty=SimpleNamespace(fits=lambda *args:False))
        incidents.poll(self.conn,now=self.now,service=service)
        self.assertEqual([i['code'] for i in self.history()],['airtime_limited'])
        service.duty.fits=lambda *args:True
        incidents.poll(self.conn,now=self.now+1,service=service)
        self.assertEqual(self.history()[0]['resolution'],'recovered')

    def test_web_observation_keeps_the_same_airtime_wait_until_the_map_can_send(self):
        self.prepare()
        self.request(state='accepted', attempts=1, sent=self.now-3, op=wire.MAP)
        self.request(attempts=0, sent=0, op=wire.MAP)
        self.conn.execute("UPDATE firmware_network_requests SET wire=X'010203' WHERE state='pending'")
        service = SimpleNamespace(ser=object(), mqtt=None, sf=7, bw_khz=125,
                                  duty=SimpleNamespace(limit_ms=288000, fits=lambda now, toa, headroom=0: headroom == 0))
        for elapsed in (0, 5, 10):
            incidents.poll(self.conn, now=self.now+elapsed, service=service)
            incidents.poll(self.conn, now=self.now+elapsed+1)
        history = self.history()
        self.assertEqual([(item['code'], item['resolved_at']) for item in history], [('airtime_limited', None)])

        service.duty.fits = lambda *args: True
        incidents.poll(self.conn, now=self.now+15, service=service)
        self.assertEqual([(item['incident_id'], item['resolution']) for item in self.history()],
                         [(history[0]['incident_id'], 'recovered')])

    def test_receiver_idle_during_the_airtime_wait_does_not_add_a_second_incident(self):
        self.prepare()
        incidents.record(self.conn, self.cid, UIDS[0], 'airtime_limited', 'reception', self.now)
        incidents.report(self.conn, self.cid, UIDS[0], 1, 6, self.now+1)
        self.assertEqual([item['code'] for item in self.history()], ['airtime_limited'])

        incidents.resolve(self.conn, self.cid, UIDS[0], self.now+2, codes={'airtime_limited'})
        incidents.report(self.conn, self.cid, UIDS[0], 1, 6, self.now+3)
        self.assertEqual([item['code'] for item in self.history() if item['resolved_at'] is None], ['receive_idle'])

    def test_rejection_is_captured_when_the_authenticated_reply_arrives(self):
        self.prepare()
        self.request(op=wire.AUTHORIZE)
        request_id=self.conn.execute('SELECT id FROM firmware_network_requests').fetchone()[0]
        expires=int(self.now+300)
        self.conn.execute('UPDATE firmware_network_requests SET expires=?',(expires,))
        key=bytes(range(16))
        service=SimpleNamespace(buf=self.buffer,sec_key=key)
        raw=wire.encode(key,'ffffffffffff',wire.AUTHORIZE|128,request_id,expires,UIDS[0],[1,255],bytes([wire.STORAGE_ERROR]))
        for _ in range(3):
            self.assertTrue(network.receive(service,raw,'lora',origin=1,now=self.now))
        self.assertEqual([i['code'] for i in self.history()],['node_storage_failed'])
        self.assertEqual(self.history()[0]['phase'],'preparation')

    def test_read_and_recovery_are_independent_and_recovery_is_durable_without_an_extra_alert(self):
        self.prepare()
        identifier=incidents.record(self.conn,self.cid,UIDS[0],'node_busy','preparation',self.now)
        notices=supervision.Notifications(self.root/'notifications.json')
        notices.operations(self.conn,self.now)
        notices.save(self.now)
        notices.read([identifier])
        self.assertIsNone(self.history()[0]['resolved_at'])
        incidents.command_result(self.conn,self.cid,UIDS[0],1,0,self.now+1)
        notices.operations(self.conn,self.now+1)
        notices.save(self.now+1)
        restored=supervision.Notifications(notices.path)
        self.assertEqual(len(restored.data['events']),1)
        self.assertTrue(restored.data['events'][0]['read'])
        self.assertEqual(restored.data['events'][0]['severity'],'recovery')
        self.assertEqual(restored.data['active'],{})

    def test_cleanup_requests_and_other_deployments_do_not_generate_campaign_incidents(self):
        self.prepare()
        for op in (5,9,10):
            self.request(op=op)
        incidents.poll(self.conn,now=self.now)
        self.assertEqual(self.history(),[])
        self.request()
        self.conn.execute("UPDATE firmware_campaigns SET deployment_uid='eeeeeeeeeeee'")
        incidents.poll(self.conn,now=self.now)
        self.assertEqual(self.history(),[])

    def test_two_observers_share_one_episode_and_one_operational_event(self):
        self.prepare()
        def observe(_):
            with sqlite3.connect(self.database,timeout=5) as conn:
                return incidents.record(conn,self.cid,UIDS[0],'node_no_response','preparation',self.now)
        with ThreadPoolExecutor(max_workers=2) as workers:
            identifiers=list(workers.map(observe,range(12)))
        self.assertEqual(len(set(identifiers)),1)
        self.assertEqual(len(self.history()),1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM operational_events WHERE code='firmware.campaign.incident'").fetchone()[0],1)

    def test_malformed_authenticated_reply_does_not_announce_recovery(self):
        self.prepare()
        self.request()
        identifier=incidents.record(self.conn,self.cid,UIDS[0],'node_no_response','preparation',self.now)
        request_id=self.conn.execute('SELECT id FROM firmware_network_requests').fetchone()[0]
        expires=int(self.now+300)
        self.conn.execute('UPDATE firmware_network_requests SET expires=?',(expires,))
        key=bytes(range(16))
        raw=wire.encode(key,'ffffffffffff',wire.AUTHORIZE|128,request_id,expires,UIDS[0],[1,255],bytes([wire.ACCEPTED]))
        self.assertFalse(network.receive(SimpleNamespace(buf=self.buffer,sec_key=key),raw,'lora',origin=1,now=self.now+1))
        self.assertEqual(self.history()[0]['incident_id'],identifier)
        self.assertIsNone(self.history()[0]['resolved_at'])

    def test_a_recovered_old_incident_does_not_hide_a_new_failure_without_a_report(self):
        self.prepare()
        incidents.record(self.conn,self.cid,UIDS[0],'node_busy','preparation',self.now-100)
        incidents.command_result(self.conn,self.cid,UIDS[0],1,0,self.now-90)
        self.conn.execute("UPDATE firmware_campaign_targets SET state='failed' WHERE device_uid=?",(UIDS[0],))
        incidents.poll(self.conn,now=self.now)
        incidents.poll(self.conn,now=self.now+1)
        self.assertEqual(len(self.history()),2)
        self.assertEqual(self.history()[0]['code'],'unknown_failure')
        self.assertEqual(self.history()[0]['phase'],'unknown')

    def test_every_current_campaign_error_has_a_localized_message(self):
        code=set()
        for name in ('firmware_campaigns.py','firmware_schedule.py'):
            tree=ast.parse((WEB.parent/'pi-service'/name).read_text())
            code.update(arg.value for item in ast.walk(tree) if isinstance(item,ast.Call) and isinstance(item.func,ast.Name) and item.func.id in ('CampaignError','_require')
                        for arg in item.args if isinstance(arg,ast.Constant) and isinstance(arg.value,str) and arg.value.startswith('campaign_'))
        tree=ast.parse((WEB/'firmware_campaign_api.py').read_text())
        code.update(arg.value for item in ast.walk(tree) if isinstance(item,ast.Call) and isinstance(item.func,ast.Name) and item.func.id=='CampaignError'
                    for arg in item.args if isinstance(arg,ast.Constant) and isinstance(arg.value,str) and arg.value.startswith('campaign_'))
        catalog=json.loads((WEB/'frontend/src/review/firmware-campaign-copy.es.json').read_text())['errors']
        self.assertEqual(code-set(catalog),set())


if __name__=='__main__':
    unittest.main()
