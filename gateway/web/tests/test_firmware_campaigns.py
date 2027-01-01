"""Campañas preparadas con API real, SQLite temporal e imágenes ESP32 de prueba."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'service')]
from buffer import GatewayBuffer
from firmware_campaigns import CampaignError, FragmentLayout, normalize_request
import firmware_campaign_api as api
import firmware_release
import identity
import web_service
from identity_fixture import authenticate, manager
from firmware_release_fixture import PUBLIC_KEY, RELEASE_KEY, sign_image
from supervision import Notifications

logging.getLogger('httpx').setLevel(logging.WARNING)
UIDS = ['000000000001', '000000000002']
VERSION = '0.0.93+010203040506'


@lru_cache(maxsize=1)
def image_bytes():
    data = bytearray(521)
    data[0] = 0xE9
    struct.pack_into('<I', data, 32, 0xABCD5432)
    data[176:208] = bytes(range(1, 33))
    data[300:312] = b'MLFW:0.0.93\0'
    return sign_image(bytes(data))


def request_body():
    data = image_bytes()
    return dict(request_id='a' * 32, device_uids=UIDS, image_id=hashlib.sha256(data).hexdigest(),
                image_size=len(data), version=VERSION, timezone='Europe/Madrid',
                start_time='23:15', end_time='04:30', starts_at='2026-11-01T00:00:00Z',
                radio_mode='coexist', max_windows=7, no_progress_window_limit=2)


class FragmentTests(unittest.TestCase):
    def test_missing_intervals_use_original_bytes_and_short_last_fragment(self):
        layout = FragmentLayout(1000)
        self.assertEqual(layout.count, 7)
        self.assertEqual(layout.byte_range(6), (960, 1000))
        self.assertEqual(layout.received(b'\x55'), 4)
        self.assertEqual(layout.missing_ranges(b'\x55'), [(160, 320), (480, 640), (800, 960)])
        self.assertEqual(layout.missing_ranges(b'\x00'), [(0, 1000)])
        self.assertEqual(layout.missing_ranges(b'\x7f'), [])

    def test_invalid_bitmaps_and_fragment_bounds_are_rejected(self):
        layout = FragmentLayout(1000)
        for bitmap in (b'', b'\x00\x00', b'\x80', b'\xff'):
            with self.assertRaises(CampaignError):
                layout.received(bitmap)
        for index in (-1, 7, True):
            with self.assertRaises(CampaignError):
                layout.byte_range(index)
        self.assertEqual(FragmentLayout(1280 * 1024).bitmap_size, 1024)

    def test_schedule_validation_rejects_ambiguous_or_coerced_inputs(self):
        cases = [dict(max_windows=True), dict(max_windows=0), dict(no_progress_window_limit=-1),
                 dict(start_time='24:00'), dict(end_time='23:15'), dict(timezone='../Europe/Madrid'),
                 dict(starts_at='2026-11-01T00:00:00'), dict(deadline_at='2026-10-31T00:00:00Z'),
                 dict(device_uids=UIDS * 2), dict(device_uids=['000000000000']),
                 dict(device_uids=[{}]), dict(image_size=True), dict(image_id='../image'),
                 dict(radio_mode='unknown'), dict(measurement_policy='pause_sampling'),
                 dict(auto_start=True)]
        for change in cases:
            with self.subTest(change=change), self.assertRaises(CampaignError):
                normalize_request(dict(request_body(), **change))
        normalized = normalize_request(dict(request_body(), starts_at='2026-11-01T01:00:00+01:00'))
        self.assertEqual(normalized['starts_at'], '2026-11-01T00:00:00+00:00')


class CampaignApiTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = self.root / 'state.db'
        self.image = self.root / 'nodo-app.bin'
        self.image.write_bytes(image_bytes())
        self.image_digest = self.image.with_name(self.image.name + '.sha256')
        self.image_digest.write_text(request_body()['image_id'])
        trust = patch.object(firmware_release, 'public_key_pem', return_value=PUBLIC_KEY)
        trust.start()
        self.addCleanup(trust.stop)
        self.buffer = GatewayBuffer(str(self.database))
        self.addCleanup(self.buffer.close)
        identity.observe(self.buffer.conn, 255, 'ffffffffffff', 1)
        for origin, uid in enumerate(UIDS, 1):
            identity.observe(self.buffer.conn, origin, uid, 1)
        self.buffer.conn.execute('INSERT INTO node_catalog VALUES(1,?,?,?,?,0)',
                                 ('0.0.92', 'Sensor', json.dumps({'device_uid': UIDS[0]}), 1000))
        self.buffer.conn.commit()
        self.identity_manager = manager()
        self.addCleanup(self.identity_manager.close)
        for obj, name, value in [(api.netstatus, 'DB_PATH', str(self.database)), (api, 'APP_BIN', self.image),
                                 (api.settingsapi, 'SETTINGS_PATH', str(self.root / 'settings.json')),
                                 (web_service, 'IDENTITY', self.identity_manager)]:
            current = patch.object(obj, name, value)
            current.start()
            self.addCleanup(current.stop)
        environment = patch.dict('os.environ', {'MODULINKR_FIRMWARE_IMAGES': str(self.root / 'images')})
        environment.start()
        self.addCleanup(environment.stop)
        maintenance = patch.object(web_service.maintenanceapi, 'pending', return_value=False)
        maintenance.start()
        self.addCleanup(maintenance.stop)
        self.client = TestClient(web_service.app, base_url='https://gateway.example',
                                 headers={'Origin': self.identity_manager.settings.public_origin})
        self.addCleanup(self.client.close)
        self.client.cookies.set(web_service.COOKIE, authenticate(self.identity_manager))

    def create(self, **changes):
        return self.client.post('/api/firmware/campaigns', json=dict(request_body(), **changes))

    def count(self, table):
        return self.buffer.conn.execute('SELECT count(*) FROM ' + table).fetchone()[0]

    def campaign_blocks(self):
        return [json.loads(row[0]) for row in self.buffer.conn.execute(
            "SELECT data_json FROM operational_events WHERE code='firmware.campaign.blocked' ORDER BY occurred_at")]

    def test_availability_records_missing_package_only_after_explicit_action(self):
        options = '/api/firmware/campaigns/options'
        availability = '/api/firmware/campaigns/availability'
        preview = '/api/firmware/campaigns/preview'
        initial = self.client.get(options).json()['image']
        self.assertTrue(initial['available'])
        self.assertIsNone(initial['blocker'])
        self.image.unlink()
        missing = self.client.get(options).json()['image']
        self.assertFalse(missing['available'])
        self.assertEqual(missing['blocker'], 'campaign_image_unavailable')
        self.assertEqual(self.client.post(preview, json=request_body()).status_code, 200)
        self.assertEqual(self.campaign_blocks(), [])

        body = {'request_id': 'c' * 32}
        for _ in range(2):
            result = self.client.post(availability, json=body)
            self.assertEqual(result.status_code, 409)
            self.assertEqual(result.json(), {'code': 'campaign_image_unavailable'})
        self.image.write_bytes(image_bytes())
        result = self.client.post(availability, json=body)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {'available': True})
        self.assertEqual([(row['operation_id'], row['reason']) for row in self.campaign_blocks()],
                         [(body['request_id'], 'campaign_image_unavailable')])
        self.assertEqual(self.count('firmware_campaigns'), 0)

    def test_options_and_availability_recheck_digest_after_package_changes(self):
        options = '/api/firmware/campaigns/options'
        availability = '/api/firmware/campaigns/availability'
        self.assertTrue(self.client.get(options).json()['image']['available'])
        previous = self.image.stat()
        changed = bytearray(image_bytes())
        changed[-1] ^= 1
        self.image.write_bytes(changed)
        os.utime(self.image, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        self.assertEqual(self.image.stat().st_size, previous.st_size)
        with patch.object(api, '_file_signature', return_value=api._file_signature(previous)):
            self.assertEqual(self.client.get(options).json()['image']['blocker'], 'campaign_image_integrity_failed')
        self.assertEqual(self.client.get(options).json()['image']['blocker'], 'campaign_image_integrity_failed')
        self.assertEqual(self.campaign_blocks(), [])
        result = self.client.post(availability, json={'request_id': 'd' * 32})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.json(), {'code': 'campaign_image_integrity_failed'})
        self.assertEqual([row['reason'] for row in self.campaign_blocks()], ['campaign_image_integrity_failed'])

        replacement = sign_image(image_bytes()[:-68].replace(b'MLFW:0.0.93\0', b'MLFW:0.0.94\0'))
        digest = hashlib.sha256(replacement).hexdigest()
        self.image.write_bytes(replacement)
        self.image_digest.write_text(digest)
        os.utime(self.image, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        installed = self.client.get(options).json()['image']
        self.assertTrue(installed['available'])
        self.assertEqual(installed['image_id'], digest)
        self.assertEqual(installed['version'], '0.0.94+010203040506')

    def test_missing_or_invalid_signature_blocks_even_with_matching_transfer_hash(self):
        unsigned = image_bytes()[:-firmware_release.SIGNATURE_BYTES]
        altered = bytes((image_bytes()[0], image_bytes()[1] ^ 1)) + image_bytes()[2:]
        for candidate in (unsigned, altered):
            with self.subTest(size=len(candidate)):
                image_id = hashlib.sha256(candidate).hexdigest()
                self.image.write_bytes(candidate)
                self.image_digest.write_text(image_id)
                self.assertFalse(self.client.get('/api/firmware/campaigns/options').json()['image']['available'])
                prepared = self.create(image_id=image_id, image_size=len(candidate))
                self.assertEqual(prepared.status_code, 409)
                self.assertEqual(prepared.json(), {'code': 'campaign_image_integrity_failed'})

    def test_malformed_campaign_and_availability_do_not_record_failures(self):
        self.image.unlink()
        availability = '/api/firmware/campaigns/availability'
        self.assertEqual(self.client.post(availability, json={'request_id': True}).status_code, 400)
        self.assertEqual(self.client.post(availability, json={'request_id': 'd' * 32, 'reason': 'untrusted'}).status_code, 400)
        self.assertEqual(self.create(start_time='24:00').status_code, 400)
        self.assertEqual(self.create(timezone_setting={}).status_code, 409)
        self.assertEqual(self.campaign_blocks(), [])

    def test_available_campaign_can_reuse_frozen_image_after_package_disappears(self):
        self.assertEqual(self.create().status_code, 201)
        self.image.unlink()
        self.assertEqual(self.create(request_id='b' * 32).status_code, 201)
        self.assertEqual(self.count('firmware_campaigns'), 2)
        self.assertEqual(self.count('firmware_campaign_images'), 1)
        self.assertEqual(self.campaign_blocks(), [])

    def test_missing_package_during_prepare_rolls_back_and_persists_reason(self):
        self.image.unlink()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: api.prepare_campaign(request_body()), range(2)))
        for result in results:
            self.assertEqual(result.status_code, 409)
            self.assertEqual(json.loads(result.body), {'code': 'campaign_image_unavailable'})
        self.assertEqual([(row['operation_id'], row['reason'], row['version']) for row in self.campaign_blocks()],
                         [(request_body()['request_id'], 'campaign_image_unavailable', VERSION)])
        for table in ('firmware_campaigns', 'firmware_campaign_targets', 'firmware_campaign_images', 'fw_bcast'):
            self.assertEqual(self.count(table), 0)

    def test_current_compilation_is_excluded_but_different_build_is_allowed(self):
        current = dict(origin=1,device_uid=UIDS[0],online=True)
        self.buffer.conn.execute('UPDATE node_catalog SET fw_version=?,t_updated=?,catalog_json=? WHERE origin_id=1',
                                 (VERSION,time.time(),json.dumps({'device_uid':UIDS[0],'boot_id':1})))
        self.buffer.conn.commit()
        with patch.object(api.netstatus,'network_state',return_value={'nodes':[current]}):
            options=self.client.get('/api/firmware/campaigns/options').json()
            self.assertTrue(options['nodes'][0]['version_current'])
            for path in ('/api/firmware/campaigns/preview','/api/firmware/campaigns'):
                result=self.client.post(path,json=request_body())
                self.assertEqual(result.status_code,409,result.text)
                self.assertEqual(result.json()['code'],'campaign_image_already_installed')
            self.assertEqual([row['reason'] for row in self.campaign_blocks()], ['campaign_image_already_installed'])
            self.buffer.conn.execute('UPDATE node_catalog SET fw_version=? WHERE origin_id=1',('0.0.93+bbbbbbbbbbbb',))
            self.buffer.conn.commit()
            self.assertEqual(self.client.post('/api/firmware/campaigns/preview',json=request_body()).status_code,200)

    def test_older_release_is_refused_even_for_an_offline_target_in_a_mixed_selection(self):
        body = request_body()
        with self.buffer.conn as conn:
            conn.execute("UPDATE node_catalog SET fw_version='0.0.100+abcdef012345' WHERE origin_id=1")
        with patch.object(api.netstatus, 'network_state', return_value={'nodes': []}):
            for path in ('/api/firmware/campaigns/preview', '/api/firmware/campaigns'):
                result = self.client.post(path, json=body)
                self.assertEqual(result.status_code, 409, result.text)
                self.assertEqual(result.json()['code'], 'downgrade_blocked')
            self.assertEqual([row['reason'] for row in self.campaign_blocks()], ['downgrade_blocked'])
            self.assertEqual(self.count('firmware_campaigns'), 0)
            self.assertEqual(self.count('firmware_campaign_images'), 0)
            with self.buffer.conn as conn:
                conn.execute('UPDATE node_catalog SET catalog_json=? WHERE origin_id=1',
                             (json.dumps({'device_uid': 'abcdef123456'}),))
            mismatch = self.client.post('/api/firmware/campaigns/preview', json=body)
            self.assertEqual(mismatch.status_code, 409)
            self.assertEqual(mismatch.json()['code'], 'campaign_device_identity_blocked')

    def test_old_boot_or_disconnected_report_does_not_claim_current_image(self):
        for boot,online in ((2,True),(1,False)):
            self.buffer.conn.execute('UPDATE node_catalog SET fw_version=?,t_updated=?,catalog_json=? WHERE origin_id=1',
                                     (VERSION,1000,json.dumps({'device_uid':UIDS[0],'boot_id':boot})))
            self.buffer.conn.commit()
            with patch.object(api.netstatus,'network_state',return_value={'nodes':[dict(origin=1,device_uid=UIDS[0],online=online)]}):
                report=self.client.get('/api/firmware/campaigns/options').json()['nodes'][0]
                self.assertFalse(report['version_current'])
                self.assertEqual(report['version_observed_at'],1000)
                self.assertEqual(self.client.post('/api/firmware/campaigns/preview',json=request_body()).status_code,200)

    def test_preparation_keeps_offline_devices_and_does_not_enqueue_radio(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.text)
        campaign = response.json()
        self.assertEqual(campaign['state'], 'draft')
        self.assertFalse(campaign['execution_available'])
        self.assertEqual([row['device_uid'] for row in campaign['targets']], UIDS)
        self.assertEqual(campaign['targets'][0]['initial_version'], '0.0.92')
        self.assertIsNone(campaign['targets'][1]['initial_version'])
        self.assertEqual([row['received_fragments'] for row in campaign['targets']], [0, 0])
        self.assertEqual(campaign['image']['fragment_count'], 4)
        for table in ('fw_bcast', 'fw_check', 'node_probe', 'config_push'):
            self.assertEqual(self.count(table), 0)
        self.assertEqual(self.count('firmware_campaigns'), 1)
        self.assertEqual((self.root / 'images' / (request_body()['image_id'] + '.bin')).read_bytes(), image_bytes())
        self.assertNotIn(str(self.root), response.text)

    def test_retries_survive_replaced_source_and_do_not_duplicate_event(self):
        first = self.create().json()
        self.image.write_bytes(b'next compilation')
        retry = self.create(device_uids=list(reversed(UIDS)))
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(retry.json(), first)
        self.assertEqual(self.count('firmware_campaigns'), 1)
        count = self.buffer.conn.execute("SELECT count(*) FROM operational_events WHERE code='firmware.campaign.prepared'").fetchone()[0]
        self.assertEqual(count, 1)
        changed = self.create(max_windows=8)
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(changed.json()['code'], 'campaign_request_id_conflict')

    def test_retry_returns_original_campaign_after_target_installs_image(self):
        first = self.create()
        self.assertEqual(first.status_code, 201, first.text)
        with self.buffer.conn as conn:
            conn.execute('UPDATE node_catalog SET fw_version=?,t_updated=?,catalog_json=? WHERE origin_id=1',
                         (VERSION, time.time(), json.dumps({'device_uid': UIDS[0], 'boot_id': 1})))
        online = {'origin': 1, 'device_uid': UIDS[0], 'online': True}
        with patch.object(api.netstatus, 'network_state', return_value={'nodes': [online]}) as network:
            retry = self.create()
            self.assertEqual(retry.status_code, 200, retry.text)
            self.assertEqual(retry.json(), first.json())
            conflict = self.create(max_windows=8)
            self.assertEqual(conflict.json(), {'code': 'campaign_request_id_conflict'})
            network.assert_not_called()
            preview = self.client.post('/api/firmware/campaigns/preview', json=request_body())
            self.assertEqual(preview.status_code, 409)
            self.assertEqual(preview.json(), {'code': 'campaign_image_already_installed'})
        self.assertEqual(self.count('firmware_campaigns'), 1)
        self.assertEqual(self.campaign_blocks(), [])

    def test_two_simultaneous_requests_create_one_campaign(self):
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: api.prepare_campaign(request_body()), range(2)))
        self.assertEqual(sorted(row.status_code for row in results), [200, 201])
        self.assertEqual(len({json.loads(row.body)['campaign_id'] for row in results}), 1)
        self.assertEqual(self.count('firmware_campaigns'), 1)

    def test_identity_change_does_not_retarget_prepared_selection(self):
        campaign = self.create().json()
        self.buffer.conn.execute("UPDATE identity_bindings SET uid='eeeeeeeeeeee' WHERE origin=1")
        self.buffer.conn.commit()
        result = self.client.get('/api/firmware/campaigns/' + campaign['campaign_id'])
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['targets'][0]['device_uid'], UIDS[0])

    def test_conflicting_or_unverified_identity_is_rejected_without_snapshot(self):
        for change in ("UPDATE identity_bindings SET conflict=1 WHERE origin=1",
                       "UPDATE identity_bindings SET conflict=0,boot=0 WHERE origin=1"):
            self.buffer.conn.execute(change)
            self.buffer.conn.commit()
            response = self.create()
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(self.count('firmware_campaigns'), 0)
            self.assertFalse((self.root / 'images').exists())
        self.assertEqual([row['reason'] for row in self.campaign_blocks()], ['campaign_device_identity_unverified'])

    def test_full_digest_size_and_embedded_version_are_all_verified(self):
        for change in (dict(image_id='0' * 64), dict(image_size=520), dict(version='0.0.94+010203040506')):
            with self.subTest(change=change):
                response = self.create(**change)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(self.count('firmware_campaigns'), 0)
                self.assertEqual(list((self.root / 'images').iterdir()), [])

    def test_damaged_existing_artifact_is_never_overwritten(self):
        self.create()
        artifact = self.root / 'images' / (request_body()['image_id'] + '.bin')
        artifact.chmod(0o600)
        artifact.write_bytes(b'corrupt')
        response = self.create(request_id='b' * 32)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(artifact.read_bytes(), b'corrupt')
        self.assertEqual(self.count('firmware_campaigns'), 1)

    def test_symlink_cannot_substitute_artifact(self):
        directory = self.root / 'images'
        directory.mkdir()
        (directory / (request_body()['image_id'] + '.bin')).symlink_to(self.image)
        response = self.create()
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.count('firmware_campaigns'), 0)

    def test_failure_to_record_event_rolls_back_all_campaign_rows(self):
        with patch('firmware_campaigns.operational_events.append', side_effect=sqlite3.OperationalError('test failure')):
            with self.assertLogs(api.LOG, level='ERROR'):
                response = self.create()
        self.assertEqual(response.status_code, 503)
        for table in ('firmware_campaigns', 'firmware_campaign_targets', 'firmware_campaign_images'):
            self.assertEqual(self.count(table), 0)
        self.assertEqual(self.create().status_code, 201)

    def test_cancel_is_idempotent_and_records_one_result(self):
        campaign = self.create().json()
        url = '/api/firmware/campaigns/' + campaign['campaign_id'] + '/cancel'
        first = self.client.post(url)
        second = self.client.post(url)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(first.json()['state'], 'cancelled')
        self.assertEqual(self.count('fw_bcast'), 0)
        self.assertEqual(self.buffer.conn.execute("SELECT count(*) FROM operational_events WHERE code='firmware.campaign.cancelled'").fetchone()[0], 1)

    def test_persistent_draft_survives_new_connection_and_buffer_initialization(self):
        campaign = self.create().json()
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(conn.execute('SELECT state FROM firmware_campaigns').fetchone()[0], 'draft')
        reopened = GatewayBuffer(str(self.database))
        reopened.close()
        result = self.client.get('/api/firmware/campaigns/' + campaign['campaign_id'])
        self.assertEqual(result.json(), campaign)
        listed = self.client.get('/api/firmware/campaigns?limit=1&offset=0')
        self.assertEqual(listed.json()['campaigns'], [campaign])
        self.assertEqual(self.client.get('/api/firmware/campaigns?limit=0').status_code, 422)

    def test_only_ended_campaigns_can_be_archived_and_restored_without_losing_history(self):
        index = '/api/firmware/campaigns'
        campaign = self.create().json()
        endpoint = index + '/' + campaign['campaign_id']
        self.assertEqual(self.client.post(endpoint + '/archive').status_code, 409)
        completed = self.client.post(endpoint + '/cancel').json()

        archived = self.client.post(endpoint + '/archive').json()
        self.assertIsNotNone(archived['archived_at'])
        self.assertEqual(archived, {**completed, 'archived_at': archived['archived_at']})
        self.assertEqual(self.client.post(endpoint + '/archive').json(), archived)
        self.assertEqual(self.client.get(endpoint).json(), archived)
        self.assertEqual(self.client.get(index).json()['campaigns'], [])
        self.assertEqual(self.client.get(index + '?archived=true').json()['campaigns'], [archived])

        self.assertEqual(self.client.post(endpoint + '/restore').json(), completed)
        self.assertEqual(self.client.get(index).json()['campaigns'], [completed])
        self.assertEqual(self.client.get(index + '?archived=true').json()['campaigns'], [])

    def test_fast_mode_requires_an_isolated_bench_and_paused_sampling(self):
        options = dict(allow_duty_override=True, radio_mode='firmware_only', measurement_policy='pause_sampling')
        with patch('firmware_campaigns.isolated_bench', return_value=False):
            self.assertEqual(self.create(**options).json()['code'], 'campaign_fast_mode_unavailable')
        with patch('firmware_campaigns.isolated_bench', return_value=True):
            self.assertEqual(self.create(allow_duty_override=True).status_code, 400)
            self.assertEqual(self.create(**dict(options, measurement_policy=None)).status_code, 400)
            accepted = self.create(**options)
            self.assertEqual(accepted.status_code, 201, accepted.text)
        with patch('firmware_campaigns.isolated_bench', return_value=False):
            start = self.client.post('/api/firmware/campaigns/' + accepted.json()['campaign_id'] + '/start')
            self.assertEqual(start.json()['code'], 'campaign_fast_mode_unavailable')

    def test_radio_exclusive_draft_requires_sampling_pause(self):
        for policy in (None, 'buffer'):
            response = self.create(radio_mode='firmware_only', measurement_policy=policy)
            self.assertEqual(response.status_code, 400, response.text)
        response = self.create(radio_mode='firmware_only', measurement_policy='pause_sampling')
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()['settings']['measurement_policy'], 'pause_sampling')
        self.assertFalse(response.json()['execution_available'])
        self.assertEqual(self.count('fw_bcast'), 0)

    def test_delete_archived_campaign_is_atomic_repeatable_and_keeps_the_shared_image(self):
        index = '/api/firmware/campaigns'
        campaign = self.create().json()
        other = self.create(request_id='b' * 32).json()
        cid = campaign['campaign_id']
        endpoint = index + '/' + cid
        self.assertEqual(self.client.post(endpoint + '/delete').status_code, 409)
        self.assertEqual(self.client.post(endpoint + '/cancel').status_code, 200)
        self.assertEqual(self.client.post(endpoint + '/delete').status_code, 409)
        self.assertEqual(self.client.post(endpoint + '/archive').status_code, 200)
        with self.buffer.conn as conn:
            transfer = conn.execute('''INSERT INTO fw_bcast
                (xfer,path,version,total_len,sha256,block_k,block_r,state,created_ts)
                VALUES(1,'unused',?,521,?,128,10,'cancelled',1)''',
                (campaign['image']['version'], campaign['image']['image_id'])).lastrowid
            conn.execute('INSERT INTO firmware_campaign_jobs VALUES(?,?,?)', (cid, UIDS[0], transfer))
            conn.execute('INSERT INTO fw_bcast_map VALUES(?,?,?,0,1)', (transfer, 1, b''))
            conn.execute('INSERT INTO firmware_network_members VALUES(?,1,?,1,1,0,?,0)',
                         (cid, UIDS[0], time.time() + 600))

        self.assertEqual(self.client.post(endpoint + '/delete').json()['code'], 'campaign_delete_cleanup_pending')
        self.assertEqual(self.client.get(endpoint).status_code, 200)
        with self.buffer.conn as conn:
            conn.execute('UPDATE firmware_network_members SET active_until=0 WHERE campaign_id=?', (cid,))
        with patch('firmware_campaigns.operational_events.append', side_effect=sqlite3.OperationalError('test rollback')), self.assertLogs(api.LOG, level='ERROR'):
            self.assertEqual(self.client.post(endpoint + '/delete').status_code, 503)
        self.assertEqual(self.client.get(endpoint).status_code, 200)
        self.assertEqual(self.count('fw_bcast'), 1)
        self.assertEqual(self.count('firmware_campaign_deletions'), 0)

        notifications = Notifications(self.root / 'notifications.json')
        href = '#/configuracion/nodo/firmware?campaign=' + cid
        notification_key = 'firmware.incident.synthetic'
        issued = notifications.event(notification_key, 'Incidencia emitida', 'Detalle', 'warning', href, time.time(), 'opened')
        notifications.data['active'][notification_key] = issued.copy()
        for _ in range(2):
            self.assertEqual(self.client.post(endpoint + '/delete').json(), {'deleted': True})
        notifications.operations(self.buffer.conn, time.time())
        self.assertEqual(notifications.snapshot()['active'], [])
        self.assertEqual([(event['id'], event['href']) for event in notifications.snapshot()['events']], [(issued['id'], href)])
        self.assertEqual(self.client.get(endpoint).status_code, 410)
        self.assertEqual(self.client.get(index + '?archived=true').json()['campaigns'], [])
        self.assertEqual(self.client.get(index).json()['campaigns'], [other])
        self.assertEqual(self.create().status_code, 410)
        for table in ('firmware_campaign_jobs', 'firmware_network_members', 'fw_bcast', 'fw_bcast_map', 'fw_event'):
            self.assertEqual(self.count(table), 0)
        self.assertEqual(self.count('firmware_campaign_images'), 1)
        self.assertEqual(self.buffer.conn.execute("SELECT count(*) FROM operational_events WHERE code='firmware.campaign.deleted'").fetchone()[0], 1)
        self.assertTrue((self.root / 'images' / (campaign['image']['image_id'] + '.bin')).is_file())
        with self.buffer.conn as conn:
            conn.execute("UPDATE identity_bindings SET uid='eeeeeeeeeeee' WHERE origin=255")
        self.assertEqual(self.client.get(endpoint).status_code, 404)
        self.assertEqual(self.client.post(endpoint + '/delete').status_code, 404)

    def test_other_deployment_cannot_read_prepared_campaign(self):
        campaign = self.create().json()
        self.buffer.conn.execute("UPDATE identity_bindings SET uid='dddddddddddd' WHERE origin=255")
        self.buffer.conn.commit()
        self.assertEqual(self.client.get('/api/firmware/campaigns/' + campaign['campaign_id']).status_code, 404)
        self.assertEqual(self.client.get('/api/firmware/campaigns').json()['campaigns'], [])

    def test_fixed_gateway_timezone_guides_new_schedules_and_preserves_saved_ones(self):
        index = '/api/firmware/campaigns'
        api.settingsapi.set_section('mqtt', {'host': 'mqtt.example.invalid'})
        self.assertEqual(self.client.get(index + '/options').json()['timezone'], 'auto')
        setting = self.client.post('/api/ajustes', json={'timezone': 'America/Bogota'})
        self.assertEqual(setting.json(), {'ok': True, 'timezone': 'America/Bogota', 'locale': 'es'})
        self.assertEqual(api.settingsapi.get_section('mqtt'), {'host': 'mqtt.example.invalid'})
        self.assertEqual(self.client.get(index + '/options').json()['timezone'], 'America/Bogota')
        stale = self.client.post(index + '/preview', json=request_body())
        self.assertEqual((stale.status_code, stale.json()['code']), (409, 'campaign_timezone_changed'))
        self.assertEqual(self.campaign_blocks(), [])
        self.assertEqual(self.create().status_code, 409)
        self.assertEqual([row['reason'] for row in self.campaign_blocks()], ['campaign_timezone_changed'])

        request = dict(request_body(), timezone='America/Bogota', timezone_setting='America/Bogota', start_date='2026-11-01')
        review = self.client.post(index + '/preview', json=request).json()
        self.assertEqual(review['request']['starts_at'], '2026-11-02T04:15:00+00:00')
        created = self.client.post(index, json=review['request'])
        self.assertEqual(created.status_code, 201)

        self.assertEqual(self.client.post('/api/ajustes', json={'timezone': 'Europe/Madrid'}).status_code, 200)
        retry = self.client.post(index, json=review['request'])
        self.assertEqual(retry.status_code, 200)
        campaign = self.client.get(index + '/' + created.json()['campaign_id']).json()
        self.assertEqual(campaign['settings']['timezone'], 'America/Bogota')
        self.assertEqual(campaign['settings']['starts_at'], review['request']['starts_at'])
        self.assertEqual(self.client.post(index, json=dict(review['request'], request_id='c' * 32)).status_code, 409)
        self.assertEqual(self.client.post('/api/ajustes', json={'timezone': 'auto'}).status_code, 200)
        self.assertEqual(self.client.post(index, json=dict(review['request'], request_id='c' * 32)).status_code, 409)

    def test_authentication_protects_all_new_routes(self):
        campaign = self.create().json()
        self.client.cookies.clear()
        for method, url in [('get', '/api/firmware/campaigns'),
                            ('get', '/api/firmware/campaigns/' + campaign['campaign_id']),
                            ('post', '/api/firmware/campaigns/' + campaign['campaign_id'] + '/cancel'),
                            ('post', '/api/firmware/campaigns/' + campaign['campaign_id'] + '/delete')]:
            self.assertEqual(getattr(self.client, method)(url).status_code, 401)
        self.assertEqual(self.create().status_code, 401)
        self.image.unlink()
        attempt = self.client.post('/api/firmware/campaigns/availability', json={'request_id': 'e' * 32})
        self.assertEqual(attempt.status_code, 401)
        self.assertEqual(self.campaign_blocks(), [])
        self.assertEqual(self.count('firmware_campaigns'), 1)

    def test_missing_database_is_not_created_implicitly(self):
        missing = self.root / 'missing.db'
        with patch.object(api.netstatus, 'DB_PATH', str(missing)), self.assertLogs(api.LOG, level='ERROR'):
            response = self.client.get('/api/firmware/campaigns')
        self.assertEqual(response.status_code, 503)
        self.assertFalse(missing.exists())


if __name__ == '__main__':
    unittest.main()
