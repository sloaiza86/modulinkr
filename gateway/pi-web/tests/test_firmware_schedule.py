"""Calendario, límites persistentes y confirmación física de las actualizaciones."""
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import sqlite3
import time
import types
import unittest
from unittest.mock import patch

import test_firmware_campaigns as fixtures
from test_firmware_campaigns import UIDS, request_body
import firmware_campaign_api as api
import firmware_schedule as schedule
import otaapi
import supervision

transport_spec = importlib.util.spec_from_file_location('campaign_transport_checks',
    fixtures.WEB.parent / 'pi-service/tests/test_firmware_install_check.py')
transport = importlib.util.module_from_spec(transport_spec)
transport_spec.loader.exec_module(transport)


def epoch(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()


class AgendaTests(unittest.TestCase):
    def test_overnight_window_has_minute_precision_and_half_open_boundaries(self):
        settings = request_body()
        settings.update(starts_at='2026-11-01T22:15:00Z', max_windows=2)
        self.assertIsNone(schedule.agenda(settings, epoch('2026-11-01T22:14:59Z'))['active_window'])
        result = schedule.agenda(settings, epoch('2026-11-01T22:15:00Z'))
        self.assertEqual(result['active_window']['number'], 1)
        self.assertEqual(result['active_window']['end'], '2026-11-02T03:30:00+00:00')
        self.assertIsNone(schedule.agenda(settings, epoch('2026-11-02T03:30:00Z'))['active_window'])
        self.assertTrue(schedule.agenda(settings, epoch('2026-11-03T03:30:00Z'))['expired'])

    def test_deadline_wins_before_nights_and_empty_preview(self):
        settings = dict(request_body(), deadline_at='2026-11-02T23:00:00Z', max_windows=7)
        result = schedule.agenda(settings, epoch('2026-11-03T00:00:00Z'))
        self.assertTrue(result['expired'])
        self.assertEqual(result['next_windows'], [])

    def test_last_day_allows_the_overnight_window_to_finish(self):
        body = request_body()
        body.pop('starts_at')
        body.update(start_date='2026-11-01', deadline_date='2026-11-03', max_windows=None)
        request = api.scheduled_body(body)
        result = schedule.agenda(request, epoch('2026-11-04T02:00:00Z'))
        self.assertIsNotNone(result['active_window'])
        self.assertEqual(result['active_window']['end'], '2026-11-04T03:30:00+00:00')
        self.assertTrue(schedule.agenda(request, epoch('2026-11-04T03:30:00Z'))['expired'])

    def test_dst_gap_and_repeat_are_one_local_night(self):
        settings = dict(request_body(), start_time='02:30', end_time='04:30', starts_at='2027-03-27T23:00:00Z', max_windows=1)
        window = schedule.agenda(settings, epoch('2027-03-28T00:00:00Z'))['next_windows'][0]
        self.assertEqual(window['start'], '2027-03-28T01:00:00+00:00')
        settings.update(starts_at='2027-10-30T22:00:00Z', end_time='02:45')
        window = schedule.agenda(settings, epoch('2027-10-30T22:00:00Z'))['next_windows'][0]
        self.assertEqual(window['start'], '2027-10-31T00:30:00+00:00')
        self.assertEqual(window['end'], '2027-10-31T01:45:00+00:00')


class SchedulerTests(unittest.TestCase):
    setUp = fixtures.CampaignApiTests.setUp
    create = fixtures.CampaignApiTests.create
    count = fixtures.CampaignApiTests.count

    def prepare(self, **extra):
        self.now = epoch('2026-11-01T23:00:00Z')
        settings = dict(starts_at='2026-11-01T22:15:00Z', max_windows=1)
        settings.update(extra)
        response = self.create(**settings)
        self.assertEqual(response.status_code, 201, response.text)
        self.cid = response.json()['campaign_id']
        self.directory = self.root / 'images'
        schedule.tick(self.buffer.conn, self.directory, self.now)
        with patch('time.time', return_value=self.now):
            response = self.client.post(f'/api/firmware/campaigns/{self.cid}/start')
        return response

    def direct(self, origin=1, at=None):
        at = self.now if at is None else at
        conn = self.buffer.conn
        conn.execute('INSERT OR REPLACE INTO node_status(origin,last_seen,parent_id,parent_updated,hop_count) VALUES(?,?,?,?,?)', (origin, at, 255, at, 1))
        uid, boot = conn.execute('SELECT uid,boot FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
        previous = conn.execute('SELECT tx_counter FROM lora_return_routes WHERE origin=?', (origin,)).fetchone()
        observed = dict(origin_id=origin, dest_id=255, hop_src=origin, hop_dst=255, device_uid=uid,
            boot_id=boot, tx_uid=uid, tx_boot=boot, identity_verified=True, tx_counter=1+previous[0] if previous else 1)
        self.assertTrue(self.buffer.learn_lora_return_route(observed, at))

    def disconnect(self, origin=1):
        with self.buffer.conn as conn:
            conn.execute('UPDATE node_status SET last_seen=0 WHERE origin=?', (origin,))
            conn.execute('DELETE FROM lora_return_routes WHERE origin=?', (origin,))

    def gateway(self):
        self.sent = []
        service = types.SimpleNamespace(buf=self.buffer, _tx=self.sent.append,
            _config_hop=lambda origin: origin, _next_gw_seq=lambda: 1, net_id=1,
            max_ttl=6, sec_key=None, _gw_sec_ts=lambda: 0, _bcast_inst_chk=0,
            _bcast_inst2_chk=0, bcast=None)
        for name in transport.names:
            setattr(service, name, types.MethodType(transport.namespace[name], service))
        return service

    def queued_jobs(self, **settings):
        self.assertEqual(self.prepare(max_windows=2, **settings).status_code, 200)
        for origin in (1, 2):
            self.direct(origin)
        schedule.tick(self.buffer.conn, self.directory, self.now)
        return dict(self.buffer.conn.execute('SELECT target,id FROM fw_bcast'))

    def ready(self, bid, origin):
        self.buffer.conn.execute("UPDATE fw_bcast SET state='ready' WHERE id=?", (bid,))
        self.buffer.conn.execute('INSERT OR REPLACE INTO fw_bcast_map VALUES(?,?,?,?,?)',
                                 (bid, origin, b'\x0f', 0, self.now))
        self.buffer.conn.commit()

    def api_nodes(self):
        nodes = [dict(origin=origin, device_uid=UIDS[origin-1], fw_version='0.0.92', online=True,
                      parent_id=255, hop_count=1) for origin in (1, 2)]
        self.buffer.conn.execute('INSERT OR REPLACE INTO node_catalog VALUES(2,?,?,?,?,0)',
                                 ('0.0.92', 'Sensor 2', json.dumps({'device_uid': UIDS[1]}), self.now))
        self.buffer.conn.commit()
        for obj, name, value in [(otaapi, 'DB_PATH', str(self.database)),
                                 (otaapi, 'APP_BIN', self.image)]:
            current = patch.object(obj, name, value)
            current.start()
            self.addCleanup(current.stop)
        for name, value in [('network_state', {'nodes': nodes}),
                            ('gateway_link_state', {'service_online': True, 'lora_link': True})]:
            current = patch.object(otaapi.netstatus, name, return_value=value)
            current.start()
            self.addCleanup(current.stop)
        return nodes

    def verified(self, bid, origin):
        self.ready(bid, origin)
        xfer, digest = self.buffer.conn.execute('SELECT xfer,sha256 FROM fw_bcast WHERE id=?', (bid,)).fetchone()
        self.buffer.conn.execute('INSERT OR REPLACE INTO fw_report(origin,report_id,xfer,sha256,phase,cause,missing,total,ts) VALUES(?,1,?,?,2,15,0,4,?)',
                                 (origin, xfer, digest, self.now))
        self.buffer.conn.commit()

    def test_newer_version_after_preparation_blocks_start_and_resume(self):
        self.now = epoch('2026-11-01T23:00:00Z')
        cid = self.create().json()['campaign_id']
        conn = self.buffer.conn
        schedule.tick(conn, self.root / 'images', self.now)
        with patch('time.time', return_value=self.now):
            for action, expected_state in (('start', 'draft'), ('resume', 'paused')):
                with conn:
                    conn.execute("UPDATE node_catalog SET fw_version='0.0.100' WHERE origin_id=1")
                path = f'/api/firmware/campaigns/{cid}/'
                result = self.client.post(path + action)
                self.assertEqual(result.status_code, 409, result.text)
                self.assertEqual(result.json()['code'], 'downgrade_blocked')
                self.assertEqual(conn.execute('SELECT state FROM firmware_campaigns').fetchone()[0], expected_state)
                self.assertEqual(self.count('fw_bcast'), 0)
                with conn:
                    conn.execute("UPDATE node_catalog SET fw_version='0.0.93+222222222222' WHERE origin_id=1")
                self.assertEqual(self.client.post(path + action).status_code, 200)
                self.assertEqual(self.client.post(path + 'pause').status_code, 200)

    def test_transfer_association_does_not_depend_on_the_visible_campaign_page(self):
        jobs = self.queued_jobs()
        self.api_nodes()
        for index in range(12):
            response = self.create(request_id=f'{index + 1:032x}')
            self.assertEqual(response.status_code, 201, response.text)
        self.buffer.conn.execute('UPDATE firmware_campaigns SET created_at=1 WHERE campaign_id=?', (self.cid,))
        self.buffer.conn.commit()
        first_page = self.client.get('/api/firmware/campaigns?limit=11&offset=0').json()['campaigns']
        self.assertNotIn(self.cid, [item['campaign_id'] for item in first_page])
        overview = self.client.get('/api/firmware/campaigns?limit=3&active_first=true').json()['campaigns']
        self.assertEqual([item['campaign_id'] for item in overview],
                         [self.cid, first_page[0]['campaign_id'], first_page[1]['campaign_id']])
        second_page = self.client.get('/api/firmware/campaigns?limit=11&offset=10').json()['campaigns']
        self.assertEqual(len(first_page), 11)
        self.assertEqual(len(second_page), 3)
        self.assertEqual(first_page[10]['campaign_id'], second_page[0]['campaign_id'])
        self.assertFalse({item['campaign_id'] for item in first_page[:10]} & {item['campaign_id'] for item in second_page})
        self.assertIn(self.cid, [item['campaign_id'] for item in second_page])
        with patch('time.time', return_value=self.now):
            nodes = otaapi.firmware_difusion()['nodos']
        self.assertEqual([node['campaign_id'] for node in nodes], [self.cid, self.cid])
        self.buffer.conn.execute('DELETE FROM firmware_campaign_jobs WHERE bcast_id=?', (jobs[1],))
        self.buffer.conn.commit()
        with patch('time.time', return_value=self.now):
            nodes = otaapi.firmware_difusion()['nodos']
        independent = next(node for node in nodes if node['job_id'] == jobs[1])
        self.assertIsNone(independent['campaign_id'])

    def test_manual_actions_follow_campaign_window_and_pause(self):
        jobs = self.queued_jobs(auto_install=False)
        self.api_nodes()
        for origin in (1, 2):
            self.verified(jobs[origin], origin)
        for state in ('paused', 'cancelled', 'expired', 'scheduled'):
            with self.subTest(state=state):
                self.buffer.conn.execute('UPDATE firmware_campaigns SET state=? WHERE campaign_id=?', (state, self.cid))
                self.buffer.conn.commit()
                if state == 'scheduled':
                    self.now += 7 * 3600
                    self.direct()
                with patch('time.time', return_value=self.now):
                    node = otaapi.firmware_difusion()['nodos'][0]
                    self.assertFalse(node['can_check'])
                    self.assertFalse(node['can_install'])
                    self.assertEqual(otaapi.firmware_comprobar({'id': jobs[1], 'origin': 1}).status_code, 409)
                    self.assertEqual(otaapi.firmware_instalar({'id': jobs[1]}).status_code, 409)
        self.assertEqual(self.count('fw_check'), 0)
        self.assertEqual(self.buffer.conn.execute('SELECT state FROM fw_bcast WHERE id=?', (jobs[1],)).fetchone()[0], 'ready')

    def test_manual_install_proceeds_while_another_install_check_waits_offline(self):
        jobs = self.queued_jobs(auto_install=False)
        nodes = self.api_nodes()
        for origin in (1, 2):
            self.verified(jobs[origin], origin)
        self.buffer.conn.execute("UPDATE fw_bcast SET state='install_req' WHERE id=?", (jobs[1],))
        self.buffer.conn.execute("INSERT INTO fw_check(bcast_id,origin,state,created_ts) VALUES(?,1,'checking',?)", (jobs[1], self.now))
        self.disconnect()
        nodes[0]['online'] = False
        with patch('time.time', return_value=self.now):
            node = otaapi.firmware_difusion()['nodos'][1]
            self.assertTrue(node['can_install'])
            result = otaapi.firmware_instalar({'id': jobs[2]})
        self.assertIsInstance(result, dict)
        self.assertEqual(dict(self.buffer.conn.execute('SELECT target,state FROM fw_bcast')), {1: 'install_req', 2: 'install_req'})
        self.assertEqual(self.count('fw_check'), 1)

    def test_manual_install_waits_when_another_install_order_was_sent(self):
        jobs = self.queued_jobs(auto_install=False)
        self.api_nodes()
        self.verified(jobs[2], 2)
        self.buffer.conn.execute("UPDATE fw_bcast SET state='installing' WHERE id=?", (jobs[1],))
        self.disconnect()
        with patch('time.time', return_value=self.now):
            self.assertFalse(otaapi.firmware_difusion()['nodos'][1]['can_install'])
            self.assertEqual(otaapi.firmware_instalar({'id': jobs[2]}).status_code, 409)

    def test_pending_verification_cannot_transmit_when_campaign_disallows_it(self):
        jobs = self.queued_jobs(auto_install=False)
        self.ready(jobs[1], 1)
        self.buffer.conn.execute('INSERT INTO fw_check(bcast_id,origin,created_ts) VALUES(?,1,?)', (jobs[1], self.now))
        self.buffer.conn.commit()
        service = self.gateway()
        for state in ('paused', 'cancelled', 'expired', 'scheduled'):
            with self.subTest(state=state):
                self.buffer.conn.execute('UPDATE firmware_campaigns SET state=? WHERE campaign_id=?', (state, self.cid))
                self.buffer.conn.commit()
                if state == 'scheduled':
                    self.now += 7 * 3600
                    self.direct()
                with patch('time.time', return_value=self.now):
                    self.assertFalse(service.campaign_allows(jobs[1]))
                    service.ota_check_tick(10)
                    service._install_image_ready(jobs[1], 1, 0, 11)
                self.assertEqual(self.sent, [])

    def test_verification_pause_keeps_map_and_restarts_poll_budget(self):
        jobs = self.queued_jobs(auto_install=False)
        self.ready(jobs[1], 1)
        self.buffer.conn.execute('INSERT INTO fw_check(bcast_id,origin,created_ts) VALUES(?,1,?)', (jobs[1], self.now))
        self.buffer.conn.commit()
        service = self.gateway()
        with patch('time.time', side_effect=lambda: self.now):
            service.ota_check_tick(10)
            self.assertEqual(len(self.sent), 1)
            self.assertEqual(self.client.post(f'/api/firmware/campaigns/{self.cid}/pause').status_code, 200)
            self.now += 600
            self.direct()
            service.ota_check_tick(610)
            self.assertEqual(len(self.sent), 1)
            self.assertNotIn((jobs[1], 1), service._install_image_checks)
            schedule.tick(self.buffer.conn, self.directory, self.now)
            self.assertEqual(self.client.post(f'/api/firmware/campaigns/{self.cid}/resume').status_code, 200)
            service.ota_check_tick(612)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(service._install_image_checks[(jobs[1], 1)]['attempts'], 1)
        self.assertEqual(self.count('fw_check'), 1)
        self.assertEqual(self.buffer.conn.execute('SELECT bits FROM fw_bcast_map WHERE bcast_id=?', (jobs[1],)).fetchone()[0], b'\x0f')

    def test_cancel_during_install_check_stops_following_polls(self):
        jobs = self.queued_jobs()
        self.ready(jobs[1], 1)
        service = self.gateway()
        with patch('time.time', return_value=self.now):
            service.bcast_install_tick(10)
            self.assertEqual(len(self.sent), 1)
            self.assertEqual(self.client.post(f'/api/firmware/campaigns/{self.cid}/cancel').status_code, 200)
            service.bcast_install_tick(50)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.buffer.conn.execute('SELECT state FROM fw_bcast WHERE id=?', (jobs[1],)).fetchone()[0], 'cancelled')

    def test_disconnected_install_check_yields_to_next_download_and_reconnects(self):
        jobs = self.queued_jobs()
        self.ready(jobs[1], 1)
        service = self.gateway()
        started = []
        service.bcast_start = lambda operation, now: started.append(operation['id'])
        with patch('time.time', side_effect=lambda: self.now):
            service.bcast_install_tick(10)
            self.disconnect()
            self.now += 600
            self.direct(2)
            service.bcast_install_tick(610)
            service.bcast_tick(611)
            self.assertEqual(started, [jobs[2]])
            self.assertEqual(len(self.sent), 1)
            self.assertNotIn((jobs[1], 1), service._install_image_checks)
            self.direct(1)
            service.bcast_install_tick(614)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(service._install_image_checks[(jobs[1], 1)]['attempts'], 1)
        self.assertEqual(self.buffer.conn.execute('SELECT state,auto_install FROM fw_bcast WHERE id=?', (jobs[1],)).fetchone(), ('install_req', 1))
        self.assertEqual(self.buffer.conn.execute('SELECT bits FROM fw_bcast_map WHERE bcast_id=?', (jobs[1],)).fetchone()[0], b'\x0f')

    def test_next_auto_install_proceeds_while_first_node_is_disconnected(self):
        jobs = self.queued_jobs()
        self.ready(jobs[1], 1)
        self.ready(jobs[2], 2)
        service = self.gateway()
        with patch('time.time', return_value=self.now):
            service.bcast_install_tick(10)
            self.disconnect()
            service.bcast_install_tick(12)
            xfer, digest = self.buffer.conn.execute('SELECT xfer,sha256 FROM fw_bcast WHERE id=?', (jobs[2],)).fetchone()
            service._install_image_map({'origin_id':2, 'payload':xfer.to_bytes(4, 'little') + b'\x00\x01\x0f'})
            self.buffer.conn.execute('INSERT INTO fw_report(origin,report_id,xfer,sha256,phase,cause,missing,total,ts) VALUES(2,1,?,?,2,15,0,4,?)', (xfer, digest, self.now))
            self.buffer.conn.commit()
            service.bcast_install_tick(14)
        self.assertEqual(self.sent[-1][transport.protocol.OFF_FRAME_TYPE], transport.protocol.FRAME_FW_INSTALL)
        self.assertEqual(self.sent[-1][transport.protocol.OFF_DEST_ID], 2)
        self.assertEqual(dict(self.buffer.conn.execute('SELECT target,state FROM fw_bcast')), {1:'install_req', 2:'installing'})

    def test_install_margin_releases_turn_without_sending_order(self):
        jobs = self.queued_jobs()
        self.ready(jobs[1], 1)
        service = self.gateway()
        started = []
        service.bcast_start = lambda operation, now: started.append(operation['id'])
        self.now = epoch('2026-11-02T03:30:00Z') - 301
        self.direct(1)
        self.direct(2)
        with patch('time.time', side_effect=lambda: self.now):
            service.bcast_install_tick(10)
            self.now += 2
            service.bcast_install_tick(12)
            service.bcast_tick(13)
        self.assertEqual(started, [jobs[2]])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][transport.protocol.OFF_FRAME_TYPE], transport.protocol.FRAME_FW_BCAST_POLL)

    def test_install_already_sent_keeps_radio_turn_when_node_disconnects(self):
        jobs = self.queued_jobs()
        self.buffer.conn.execute("UPDATE fw_bcast SET state='installing' WHERE id=?", (jobs[1],))
        self.disconnect()
        service = self.gateway()
        with patch('time.time', return_value=self.now):
            self.assertTrue(self.buffer.ota_blocks_radio(lambda bid: service.campaign_allows(bid, installing=True)))

    def test_only_direct_route_enqueues_and_guard_stops_outside_window_and_pause(self):
        self.assertEqual(self.prepare().status_code, 200)
        self.direct()
        schedule.tick(self.buffer.conn, self.directory, self.now)
        self.assertEqual(self.count('fw_bcast'), 1)
        bid = self.buffer.conn.execute('SELECT id FROM fw_bcast').fetchone()[0]
        self.assertTrue(schedule.allowed(self.buffer.conn, bid, now=self.now))
        self.assertFalse(schedule.allowed(self.buffer.conn, bid, now=self.now + 86400))
        self.client.post(f'/api/firmware/campaigns/{self.cid}/pause')
        self.assertFalse(schedule.allowed(self.buffer.conn, bid, now=self.now))
        schedule.tick(self.buffer.conn, self.directory, self.now + 86400)
        self.assertEqual(self.client.get(f'/api/firmware/campaigns/{self.cid}').json()['state'], 'expired')
        self.assertEqual(self.count('firmware_campaign_notices'), 1)
        schedule.tick(self.buffer.conn, self.directory, self.now + 86401)
        self.assertEqual(self.count('firmware_campaign_notices'), 1)

    def test_restart_reuses_job_and_received_bitmap_is_not_confirmation(self):
        self.assertEqual(self.prepare(device_uids=[UIDS[0]]).status_code, 200)
        self.direct()
        schedule.tick(self.buffer.conn, self.directory, self.now)
        bid, xfer, digest = self.buffer.conn.execute('SELECT id,xfer,sha256 FROM fw_bcast').fetchone()
        self.buffer.conn.execute("UPDATE fw_bcast SET state='ready' WHERE id=?", (bid,))
        self.buffer.conn.execute('INSERT INTO fw_bcast_map VALUES(?,?,?,?,?)', (bid, 1, b'\x0f', 0, self.now))
        self.buffer.conn.commit()
        with sqlite3.connect(self.database) as restarted:
            schedule.tick(restarted, self.directory, self.now + 1)
        result = self.client.get(f'/api/firmware/campaigns/{self.cid}').json()
        self.assertEqual(result['targets'][0]['received_fragments'], 4)
        self.assertEqual(result['state'], 'scheduled')
        self.assertEqual(self.count('fw_bcast'), 1)
        self.buffer.conn.execute('INSERT OR REPLACE INTO fw_report(origin,report_id,xfer,sha256,phase,cause,missing,total,ts) VALUES(1,1,?,?,4,0,0,4,?)', (xfer, digest, self.now + 2))
        self.buffer.conn.commit()
        schedule.tick(self.buffer.conn, self.directory, self.now + 3)
        self.assertEqual(self.client.get(f'/api/firmware/campaigns/{self.cid}').json()['state'], 'completed')
        notifications = supervision.Notifications(self.root / 'notifications.json')
        notifications.operations(self.buffer.conn, self.now + 4)
        notifications.save(self.now + 4)
        reloaded = supervision.Notifications(self.root / 'notifications.json')
        reloaded.operations(self.buffer.conn, self.now + 5)
        self.assertEqual(len([item for item in reloaded.data['events'] if item['key'].startswith('firmware.campaign.')]), 1)

    def test_disconnected_target_yields_to_another_node_and_install_has_margin(self):
        self.prepare()
        self.direct()
        schedule.tick(self.buffer.conn, self.directory, self.now)
        self.disconnect()
        self.direct(2)
        schedule.tick(self.buffer.conn, self.directory, self.now)
        candidate = self.buffer.bcast_active(lambda bid: schedule.allowed(self.buffer.conn, bid, now=self.now))
        self.assertEqual(candidate['target'], 2)
        end = epoch('2026-11-02T03:30:00Z')
        self.direct(2, at=end - 299)
        self.assertTrue(schedule.allowed(self.buffer.conn, candidate['id'], now=end - 299))
        self.assertFalse(schedule.allowed(self.buffer.conn, candidate['id'], installing=True, now=end - 299))

    def test_transfer_failure_retries_next_window_without_resetting_received_fragments(self):
        self.prepare()
        self.direct()
        schedule.tick(self.buffer.conn, self.directory, self.now)
        self.buffer.conn.execute("UPDATE firmware_campaigns SET settings_json=json_set(settings_json,'$.max_windows',2)")
        self.buffer.conn.execute("UPDATE fw_bcast SET state='failed'")
        self.buffer.conn.execute("UPDATE firmware_campaign_targets SET received_map=? WHERE device_uid=?", (b'\x03', UIDS[0]))
        self.now += 86400
        self.direct()
        schedule.tick(self.buffer.conn, self.directory, self.now)
        self.assertEqual(self.buffer.conn.execute('SELECT state FROM fw_bcast').fetchone()[0], 'offering')
        self.assertEqual(self.count('fw_bcast'), 1)
        self.assertEqual(self.buffer.conn.execute('SELECT received_map FROM firmware_campaign_targets WHERE device_uid=?', (UIDS[0],)).fetchone()[0], b'\x03')

    def test_late_boot_report_updates_evidence_without_reopening_expired_campaign(self):
        self.prepare(device_uids=[UIDS[0]])
        self.direct()
        schedule.tick(self.buffer.conn, self.directory, self.now)
        bid, xfer, digest = self.buffer.conn.execute('SELECT id,xfer,sha256 FROM fw_bcast').fetchone()
        schedule.tick(self.buffer.conn, self.directory, self.now + 86400)
        self.buffer.conn.execute('INSERT OR REPLACE INTO fw_report(origin,report_id,xfer,sha256,phase,cause,missing,total,ts) VALUES(1,1,?,?,4,0,0,4,?)', (xfer, digest, self.now + 86401))
        self.buffer.conn.commit()
        schedule.tick(self.buffer.conn, self.directory, self.now + 86402)
        result = self.client.get(f'/api/firmware/campaigns/{self.cid}').json()
        self.assertEqual(result['state'], 'expired')
        self.assertEqual(result['targets'][0]['state'], 'confirmed')
        self.assertEqual(self.count('fw_bcast'), 1)
        self.assertEqual(self.buffer.conn.execute('SELECT code,confirmed FROM firmware_campaign_notices').fetchone(), ('expired', 0))

    def test_preparation_accepts_254_distinct_offline_identities(self):
        for origin in range(3, 255):
            fixtures.identity.observe(self.buffer.conn, origin, f'{origin:012x}', 1)
        self.buffer.conn.commit()
        response = self.create(device_uids=[f'{origin:012x}' for origin in range(1,255)])
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(len(response.json()['targets']), 254)
        self.assertEqual(self.count('fw_bcast'), 0)

    def test_exclusive_mode_cannot_activate_and_does_not_enqueue(self):
        response = self.prepare(radio_mode='firmware_only', measurement_policy='pause_sampling')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['code'], 'radio_maintenance_unavailable')
        self.assertEqual(self.count('fw_bcast'), 0)

    def test_identity_changed_blocks_existing_job(self):
        self.prepare()
        self.direct()
        schedule.tick(self.buffer.conn, self.directory, self.now)
        bid = self.buffer.conn.execute('SELECT id FROM fw_bcast').fetchone()[0]
        self.buffer.conn.execute("UPDATE identity_bindings SET uid='000000000099' WHERE origin=1")
        self.buffer.conn.commit()
        self.assertFalse(schedule.allowed(self.buffer.conn, bid, now=self.now))

    def test_preview_resolves_chosen_local_date_without_browser_timezone(self):
        body = request_body()
        body.pop('starts_at')
        body.update(start_date='2026-11-01', deadline_date='2026-11-03')
        response = self.client.post('/api/firmware/campaigns/preview', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['request']['starts_at'], '2026-11-01T22:15:00+00:00')
        self.assertEqual(response.json()['request']['deadline_at'], '2026-11-04T03:30:00+00:00')
