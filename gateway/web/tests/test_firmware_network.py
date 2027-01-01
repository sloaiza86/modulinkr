"""Campañas reales con SQLite y módulos ESP32 compilados sobre flash simulada."""
from datetime import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import struct
import sys
import types
import unittest
from unittest.mock import patch

import test_firmware_campaigns as fixtures
from test_firmware_campaigns import UIDS
from firmware_campaigns import FRAGMENT_SIZE
import firmware_schedule as schedule
import firmware_network as network
import firmware_network_wire as wire
from radio_rx_parser import SERIAL_LINE_MAX, TX_LINE_OVERHEAD
import protocol
from sqlite_contention import transaction

KEY = bytes(range(16))
ROOT = fixtures.WEB.parents[1]


class WireTests(unittest.TestCase):
    def test_lora_and_cellular_limits_and_signature(self):
        raw = wire.encode(KEY, 'ffffffffffff', wire.AUTHORIZE, 1, 1800000300, UIDS[0], list(range(255, 239, -1)), bytes(84))
        self.assertLessEqual(len(raw), 184)
        self.assertEqual(wire.decode(KEY, 'ffffffffffff', raw).body, bytes(84))
        data = wire.encode(KEY, 'ffffffffffff', wire.ORIGINAL, 2, 1800000300, UIDS[0], [1], bytes(166))
        self.assertLess(len(json.dumps(dict(schema_version='4.0', deployment_id='ffffffffffff', kind='firmware', origin=255, body=data.hex()))), 768)
        changed = bytearray(raw); changed[-1] ^= 1
        for invalid, root in [(bytes(changed), 'ffffffffffff'), (raw, 'eeeeeeeeeeee')]:
            with self.assertRaises(ValueError):
                wire.decode(KEY, root, invalid)

    def test_invalid_paths_are_rejected(self):
        for path in ([], [1, 1], [255, 1, 255, 2], [0], [True], list(range(1, 18))):
            with self.assertRaises(ValueError):
                wire.encode(KEY, 'ffffffffffff', wire.PROBE, 1, 1800000300, UIDS[0], path)

    def test_largest_firmware_messages_fit_radio_and_modem_buffers(self):
        conn=sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        fixtures.identity.init(conn)
        conn.execute('CREATE TABLE node_catalog(origin_id INTEGER PRIMARY KEY,t_updated REAL,catalog_json TEXT)')
        fixtures.identity.observe(conn,255,'ffffffffffff',1)
        fixtures.identity.observe(conn,15,UIDS[0],1)
        counter=iter(range(1,10))
        context=types.SimpleNamespace(conn=conn,uid='ffffffffffff',boot=1,
            nonce=lambda:(1,next(counter)),frame_destination=lambda origin, _kind:UIDS[0] if origin else '000000000000')
        path=[255,*range(1,16)]
        authorization=wire.encode(KEY,'ffffffffffff',wire.AUTHORIZE,1,1800000300,UIDS[0],path,bytes(84))
        frame=protocol.build_firmware_network(path[-1],path[1],wire.CONTROL,authorization,1,1,len(path),KEY,1800000000)
        frame=protocol.identity_frame(frame,context,KEY)
        self.assertLessEqual(len(frame),242)
        page=wire.encode(KEY,'ffffffffffff',wire.MAP|0x80,2,1800000300,UIDS[0],path[::-1],bytes(9+wire.MAP_PAGE))
        self.assertLessEqual(len(page),protocol.IDENTITY_MAX_PAYLOAD)
        self.assertLessEqual(len(page)+protocol.IDENTITY_OVERHEAD,242)
        original=struct.pack('<IH',1,8191)+bytes(160)
        frame=protocol.build_firmware_network(0,0,wire.DATA,original,3,1,1,KEY,1800000000)
        frame=protocol.identity_frame(frame,context,KEY)
        self.assertEqual(len(frame),224)
        self.assertEqual(protocol.identity_plain(frame,KEY)[0],original)
        self.assertLessEqual(len(frame.hex()),500)
        self.assertLess(TX_LINE_OVERHEAD + 2 * len(frame), SERIAL_LINE_MAX)
        self.assertLess(len('AT+PSEND='+frame.hex()+'\r\n'),1024)
        cellular=wire.encode(KEY,'ffffffffffff',wire.ORIGINAL,4,1800000300,UIDS[0],[1],original)
        for raw in (authorization,page,cellular):
            payload=json.dumps(dict(schema_version='4.0',kind='firmware',deployment_id='ffffffffffff',origin=255,body=raw.hex()),separators=(',',':')).encode()
            self.assertLess(len(payload)+1,768)
            self.assertLessEqual(len(payload),1024)
        with self.assertRaises(ValueError):
            protocol.build_firmware_network(1,1,wire.CONTROL,cellular,4,1,1,KEY,1800000000)


class NetworkCampaignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node_tests = ROOT/'nodo/tests'
        sys.path.insert(0, str(node_tests))
        spec = importlib.util.spec_from_file_location('firmware_network_node_fixture', node_tests/'test_firmware_network.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        runtime = module.RUNTIME.replace(
            'inline esp_partition_t partition{"ota_1",4096};\ninline std::vector<uint8_t> flash(4096,255);',
            'inline esp_partition_t partition{"ota_1",1280*1024};\ninline std::vector<uint8_t> flash(partition.size,255);')
        with patch.object(module, 'RUNTIME', runtime):
            module.FirmwareNetworkTests.setUpClass(fixtures.RELEASE_KEY)
        cls.fixture = module.FirmwareNetworkTests
        cls.Node = module.Node

    @classmethod
    def tearDownClass(cls):
        cls.fixture.tearDownClass()

    setUp = fixtures.CampaignApiTests.setUp
    create = fixtures.CampaignApiTests.create

    def prepare(self, selected=UIDS, exclusive=False, devices=None, auto_install=True, fast=False):
        self.now = datetime.fromisoformat('2026-11-01T23:00:00+00:00').timestamp()
        self.ticks = 0
        self.node_uids = devices or dict(enumerate(UIDS, 1))
        for origin, uid in self.node_uids.items():
            fixtures.identity.observe(self.buffer.conn, origin, uid, 1)
        self.buffer.conn.commit()
        self.nodes = {origin: self.Node(self.fixture.exe, origin, uid, 'ffffffffffff') for origin, uid in self.node_uids.items()}
        for node in self.nodes.values():
            self.addCleanup(node.close); node.call(f'T {int(self.now)} 1000 32')
        self.sent, self.cellular, self.data = [], [], []
        self.lora_unreachable, self.lora_data_lost = set(), set()
        def tx(frame):
            body, _ = protocol.identity_plain(frame, KEY)
            self.sent.append((frame[protocol.OFF_DEST_ID], frame[protocol.OFF_FRAME_TYPE], body))
            return True
        def cellular(publisher, payload):
            self.cellular.append((publisher, json.loads(payload)))
            return True
        self.service = types.SimpleNamespace(buf=self.buffer, sec_key=KEY, identity=object(), ser=object(), sf=7, bw_khz=125,
            net_id=1, max_ttl=16, radio_tx_available_at=0, _tx=tx, _next_gw_seq=lambda: 1, _gw_sec_ts=lambda: int(self.now), _clock_ok=lambda: True,
            duty=types.SimpleNamespace(limit_ms=360000, fits=lambda *args, **kwargs: True),
            mqtt=types.SimpleNamespace(connected=True, publish_command=cellular))
        settings = dict(device_uids=selected, starts_at='2026-11-01T22:15:00Z', auto_install=auto_install)
        if exclusive:
            settings.update(radio_mode='firmware_only', measurement_policy='pause_sampling')
        if fast:
            bench = patch('firmware_campaigns.isolated_bench', return_value=True)
            bench.start()
            self.addCleanup(bench.stop)
            settings['allow_duty_override'] = True
        response = self.create(**settings)
        self.assertEqual(response.status_code, 201, response.text)
        self.cid = response.json()['campaign_id']
        self.directory = self.root/'images'
        schedule.tick(self.buffer.conn, self.directory, self.now)
        network.tick(self.service, self.directory, self.now)
        with patch('time.time', return_value=self.now):
            response = self.client.post(f'/api/firmware/campaigns/{self.cid}/start')
        self.assertEqual(response.status_code, 200, response.text)

    def link(self, origin, parent=255):
        conn = self.buffer.conn
        with transaction(conn):
            conn.execute('INSERT OR REPLACE INTO node_status(origin,last_seen,parent_id,parent_updated,hop_count) VALUES(?,?,?,?,?)', (origin, self.now, parent, self.now, 1 if parent == 255 else 2))
        path = [origin, parent]
        while path[-1] != 255:
            next_hop = conn.execute('SELECT parent_id FROM node_status WHERE origin=?', (path[-1],)).fetchone()
            relay = next_hop[0] if next_hop and next_hop[0] else 255
            self.assertNotIn(relay, path)
            path.append(relay)
        hop = path[-2]
        uid, boot = conn.execute('SELECT uid,boot FROM identity_bindings WHERE origin=?', (origin,)).fetchone()
        hop_uid, hop_boot = conn.execute('SELECT uid,boot FROM identity_bindings WHERE origin=?', (hop,)).fetchone()
        previous = conn.execute('SELECT tx_counter FROM lora_return_routes WHERE origin=?', (origin,)).fetchone()
        observed = dict(origin_id=origin, dest_id=255, hop_src=hop, hop_dst=255,
            device_uid=uid, boot_id=boot, tx_uid=hop_uid, tx_boot=hop_boot,
            identity_verified=True, tx_counter=1+previous[0] if previous else 1, path=path)
        self.assertTrue(self.buffer.learn_lora_return_route(observed, self.now))

    def output(self, origin, results):
        for kind, value in results:
            if kind == 'R':
                raw = bytes.fromhex(value)
                message = wire.decode(KEY, 'ffffffffffff', raw)
                via = 'lora' if message.path[-1] == 255 else 'nbiot'
                if via=='lora' and origin in self.lora_unreachable:
                    continue
                self.assertTrue(network.receive(self.service, raw, via, publisher=message.path[-1] if via == 'nbiot' else None, origin=origin, now=self.now), (message.op, message.body.hex()))
            elif kind == 'D':
                self.data.append((origin, bytes.fromhex(value)))
                for target, node in self.nodes.items():
                    if target != origin and target not in self.lora_unreachable and target not in self.lora_data_lost:
                        node.call('D '+self.node_uids[origin]+' '+value)

    def step(self, count=1):
        for _ in range(count):
            self.now += 1; self.ticks += 1
            for origin, node in self.nodes.items():
                self.output(origin, node.call(f'T {int(self.now)} {1000+self.ticks*1000} 32'))
            network.tick(self.service, self.directory, self.now)
            schedule.tick(self.buffer.conn, self.directory, self.now)
            pending, self.sent = self.sent, []
            for target, frame_type, body in pending:
                if frame_type == wire.DATA:
                    self.data.append((255, body))
                    for origin,node in self.nodes.items():
                        if origin not in self.lora_unreachable and origin not in self.lora_data_lost:
                            node.call('D ffffffffffff '+body.hex())
                elif frame_type == wire.CONTROL and target not in self.lora_unreachable:
                    self.output(target, self.nodes[target].call('C '+body.hex()+' 0'))
            pending, self.cellular = self.cellular, []
            for _, message in pending:
                decoded = wire.decode(KEY, 'ffffffffffff', bytes.fromhex(message['body']))
                self.output(decoded.path[-1], self.nodes[decoded.path[-1]].call('C '+message['body']+' 1'))

    def completed(self):
        return self.buffer.conn.execute('SELECT state FROM firmware_campaigns WHERE campaign_id=?', (self.cid,)).fetchone()[0] == 'completed'

    def prepare_multipage_download(self, *, fast=False):
        fragments_per_page = 8 * wire.MAP_PAGE
        signature_size = fixtures.firmware_release.SIGNATURE_BYTES
        length = (2 * fragments_per_page + 32) * FRAGMENT_SIZE - signature_size
        body = fixtures.image_bytes()[:-signature_size].ljust(length, b'\xff')
        image = fixtures.sign_image(body)
        self.image.write_bytes(image)
        self.image_digest.write_text(hashlib.sha256(image).hexdigest())
        with patch.object(fixtures, 'image_bytes', return_value=image):
            self.prepare(selected=UIDS if fast else [UIDS[0]], auto_install=False, exclusive=fast, fast=fast)
        self.link(1)
        return image

    def map_requests(self):
        return [(struct.unpack('<IB', body)[1], state) for body, state in self.buffer.conn.execute(
            'SELECT body,state FROM firmware_network_requests WHERE campaign_id=? AND op=? ORDER BY id',
            (self.cid, wire.MAP))]

    def test_fast_shared_batch_requires_every_member_and_rechecks_only_sent_pages(self):
        self.prepare_multipage_download(fast=True)
        self.step(5)
        self.assertIsNone(self.service._firmware_fast_campaign)
        self.assertFalse(self.data)
        self.link(2)
        for _ in range(60):
            self.step()
            if self.service._firmware_fast_campaign:
                break
        self.assertEqual(self.service._firmware_fast_campaign, self.cid)
        self.service.duty.fits = lambda *a, **kw: False
        for _ in range(180):
            self.step()
            if self.map_requests().count((0, 'accepted')) == 4:
                break
        self.assertEqual([struct.unpack_from('<H', b, 4)[0] for _, b in self.data], list(range(128)))
        self.assertEqual(self.map_requests()[-2:], [(0, 'accepted'), (0, 'accepted')])
        self.assertEqual(self.buffer.conn.execute(
            'SELECT COUNT(*) FROM firmware_network_jobs WHERE substr(bitmap,1,16)=?', (bytes([255])*16,)).fetchone()[0], 2)
        with patch('firmware_campaigns.isolated_bench', return_value=False):
            self.step(2)
            self.assertIsNone(self.service._firmware_fast_campaign)
            self.assertEqual(len(self.data), 128)
            self.assertEqual(self.buffer.conn.execute(
                'SELECT state FROM firmware_campaigns WHERE campaign_id=?', (self.cid,)).fetchone()[0], 'paused')
        self.service.duty.fits = lambda *a, **kw: True
        self.step(8)
        for node in self.nodes.values():
            self.assertEqual(node.call('S')[0][1].split()[0], '0')

    def test_fast_restart_reuses_shared_fragments_and_waits_for_the_radio(self):
        self.prepare(exclusive=True, fast=True)
        self.link(1)
        self.link(2)
        for _ in range(35):
            self.step()
            if self.data:
                break
        self.assertEqual(len(self.data), 1)
        self.service.radio_tx_available_at = float('inf')
        self.step()
        self.assertTrue(self.service._firmware_fast_pending)
        self.assertEqual(len(self.data), 1)
        self.service.radio_tx_available_at = 0
        self.service = types.SimpleNamespace(**{key: value for key, value in vars(self.service).items()
                                                if not key.startswith('_firmware_')})
        for _ in range(120):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual([struct.unpack_from('<H', body, 4)[0] for _, body in self.data], list(range(4)))
        self.step(6)
        self.assertIsNone(self.service._firmware_fast_campaign)
        for node in self.nodes.values():
            self.assertEqual(node.call('S')[0][1].split()[0], '0')

    def test_direct_batch_requests_only_the_touched_map_page(self):
        self.prepare_multipage_download()
        initial = [(0, 'accepted'), (1, 'accepted'), (2, 'accepted')]
        for _ in range(50):
            self.step()
            requests = self.map_requests()
            if self.data:
                self.assertEqual(requests[:3], initial)
            if len(requests) > 3:
                break
        self.assertEqual(requests, initial + [(0, 'accepted')])
        self.assertEqual([struct.unpack_from('<H', body, 4)[0] for _, body in self.data], list(range(16)))
        pending, bitmap = self.buffer.conn.execute(
            'SELECT map_pages_pending,bitmap FROM firmware_network_jobs WHERE campaign_id=?', (self.cid,)).fetchone()
        self.assertEqual(pending, 0)
        self.assertEqual(bitmap[:2], b'\xff\xff')
        self.step()
        self.assertEqual(struct.unpack_from('<H', self.data[-1][1], 4)[0], 16)

    def test_direct_batch_waits_for_both_touched_pages_and_retries_the_same_map_request(self):
        image = self.prepare_multipage_download()
        conn = self.buffer.conn
        layout = network.FragmentLayout(len(image))
        fragments_per_page = 8 * wire.MAP_PAGE
        batch = range(fragments_per_page - 8, fragments_per_page + 8)
        self.step()
        xfer, auth_until = conn.execute(
            'SELECT xfer,auth_until FROM firmware_network_jobs WHERE campaign_id=?', (self.cid,)).fetchone()
        self.assertGreater(auth_until, self.now)
        for index in range(2 * fragments_per_page):
            if index not in batch:
                begin, end = layout.byte_range(index)
                payload = struct.pack('<IH', xfer, index) + image[begin:end]
                self.nodes[1].call('D ffffffffffff ' + payload.hex())

        initial = [(0, 'accepted'), (1, 'accepted'), (2, 'accepted')]
        for _ in range(50):
            self.step()
            if len(self.map_requests()) > len(initial):
                break
        self.assertEqual(self.map_requests(), initial + [(0, 'accepted')])
        self.assertEqual([struct.unpack_from('<H', body, 4)[0] for _, body in self.data], list(batch))
        self.lora_unreachable.add(1)
        self.step()
        self.assertEqual(self.map_requests(), initial + [(0, 'accepted'), (1, 'pending')])
        request_id, expires = conn.execute(
            "SELECT id,expires FROM firmware_network_requests WHERE campaign_id=? AND op=? AND state='pending'",
            (self.cid, wire.MAP)).fetchone()
        before = conn.execute('SELECT map_pages_pending,checked_at,bitmap FROM firmware_network_jobs WHERE campaign_id=?',
                              (self.cid,)).fetchone()
        self.assertEqual(before[:2], (1 << 1, 0))

        for page, length in ((0, wire.MAP_PAGE), (1, wire.MAP_PAGE - 1)):
            with self.subTest(page=page, length=length):
                payload = struct.pack('<BIHBB', wire.ACCEPTED, xfer, layout.count, page, 3) + bytes(length)
                reply = wire.encode(KEY, 'ffffffffffff', wire.MAP | 128, request_id, int(expires), UIDS[0], [1, 255], payload)
                self.assertFalse(network.receive(self.service, reply, 'lora', origin=1, now=self.now))
                self.assertEqual(conn.execute('SELECT state,attempts FROM firmware_network_requests WHERE id=?',
                                              (request_id,)).fetchone(), ('pending', 1))
                self.assertEqual(conn.execute('SELECT map_pages_pending,checked_at,bitmap FROM firmware_network_jobs WHERE campaign_id=?',
                                              (self.cid,)).fetchone(), before)

        self.lora_unreachable.remove(1)
        for _ in range(15):
            self.step()
            self.assertEqual(len(self.data), len(batch))
            if self.map_requests()[-1][1] == 'accepted':
                break
        self.assertEqual(self.map_requests(), initial + [(0, 'accepted'), (1, 'accepted')])
        self.assertEqual(conn.execute('SELECT state,attempts FROM firmware_network_requests WHERE id=?',
                                      (request_id,)).fetchone(), ('accepted', 2))
        self.step()
        self.assertEqual(struct.unpack_from('<H', self.data[-1][1], 4)[0], 2 * fragments_per_page)

    def test_direct_download_restarts_with_full_map_without_resending_saved_fragments(self):
        self.prepare_multipage_download()
        conn = self.buffer.conn
        for _ in range(40):
            self.step()
            if len(self.map_requests()) == 4:
                break
        self.assertEqual(self.map_requests()[-1], (0, 'accepted'))
        self.step(16)
        self.assertEqual(len(self.data), 32)
        self.lora_unreachable.add(1)
        self.step(2)
        self.assertEqual(self.map_requests()[-1], (0, 'pending'))
        self.assertEqual(conn.execute('SELECT map_pages_pending FROM firmware_network_jobs WHERE campaign_id=?',
                                      (self.cid,)).fetchone(), (1,))

        self.service = types.SimpleNamespace(**{name: value for name, value in vars(self.service).items()
                                               if not name.startswith('_firmware_network_')})
        self.lora_unreachable.remove(1)
        for _ in range(20):
            self.step()
            if len(self.data) > 32:
                break
        self.assertEqual(self.map_requests()[-4:], [(0, 'cancelled'), (0, 'accepted'), (1, 'accepted'), (2, 'accepted')])
        self.assertEqual([struct.unpack_from('<H', body, 4)[0] for _, body in self.data], list(range(33)))
        self.assertEqual(conn.execute('SELECT substr(bitmap,1,4) FROM firmware_network_jobs WHERE campaign_id=?',
                                      (self.cid,)).fetchone(), (b'\xff' * 4,))

    def test_delayed_map_cannot_downgrade_verified_image(self):
        self.prepare(selected=[UIDS[0]], auto_install=False)
        self.link(1)
        conn = self.buffer.conn
        for _ in range(30):
            self.step()
            if len(self.data) == 4:
                break
        self.assertEqual(len(self.data), 4)
        xfer = conn.execute('SELECT xfer FROM firmware_network_jobs WHERE campaign_id=?', (self.cid,)).fetchone()[0]
        self.assertTrue(network._request(self.service, self.cid, UIDS[0], 1, wire.MAP,
                                         struct.pack('<IB', xfer, 0), self.now))
        self.assertTrue(network._transmit(self.service, self.now))
        request_id, expires = conn.execute(
            "SELECT id,expires FROM firmware_network_requests WHERE campaign_id=? AND op=? AND state='pending' AND attempts=1",
            (self.cid, wire.MAP)).fetchone()
        self.sent.clear()
        with patch.object(network, '_transmit', return_value=False):
            self.step(5)
        self.assertEqual(conn.execute('SELECT verified,bitmap FROM firmware_network_jobs WHERE campaign_id=?',
                                      (self.cid,)).fetchone(), (1, b'\x0f'))

        payload = struct.pack('<BIHBBB', wire.ACCEPTED, xfer, 4, 0, 1, 0)
        reply = wire.encode(KEY, 'ffffffffffff', wire.MAP | 128, request_id, int(expires), UIDS[0], [1, 255], payload)
        network.receive(self.service, reply, 'lora', origin=1, now=self.now)
        self.assertEqual(conn.execute('SELECT verified,bitmap FROM firmware_network_jobs WHERE campaign_id=?',
                                      (self.cid,)).fetchone(), (1, b'\x0f'))
        self.assertEqual(conn.execute('SELECT state FROM fw_bcast WHERE target=1').fetchone(), ('ready',))

    def test_newer_release_during_a_shared_batch_retires_authorizations_and_stops_data(self):
        self.prepare()
        self.link(1)
        self.link(2)
        for _ in range(50):
            self.step()
            if self.data:
                break
        self.assertTrue(self.data)
        before = list(self.data)
        with self.buffer.conn as conn:
            conn.execute("UPDATE node_catalog SET fw_version='0.1.0' WHERE origin_id=1")
        self.step(5)
        self.assertEqual(self.data, before)
        self.assertIsNone(self.service._firmware_network_batch)
        self.assertEqual(conn.execute('SELECT state FROM firmware_campaigns').fetchone()[0], 'paused')
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM firmware_campaign_incidents WHERE code='downgrade_blocked'").fetchone()[0], 1)
        self.assertFalse(conn.execute('SELECT 1 FROM firmware_network_jobs WHERE auth_until>0').fetchone())
        self.assertFalse(conn.execute("SELECT 1 FROM firmware_network_requests WHERE op=?", (wire.INSTALL,)).fetchone())

    def test_two_direct_recipients_share_originals_and_confirm_boot(self):
        self.prepare()
        self.link(1); self.link(2)
        for _ in range(160):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        originals = [body for origin, body in self.data if origin == 255]
        self.assertEqual(len(originals), 4)
        self.assertEqual(self.buffer.conn.execute("SELECT COUNT(*) FROM firmware_campaign_targets WHERE state='confirmed'").fetchone()[0], 2)

    def test_relay_updates_then_distributes_its_active_image(self):
        self.prepare()
        self.link(1); self.link(2, parent=1)
        for _ in range(260):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        relay_data = [body for origin, body in self.data if origin == 1]
        self.assertTrue(relay_data)
        self.assertEqual(b''.join(body[6:] for body in relay_data), fixtures.image_bytes())

    def test_unselected_relay_distributes_without_permission_to_install(self):
        self.prepare(selected=[UIDS[1]])
        with self.buffer.conn as conn:
            conn.execute("UPDATE node_catalog SET fw_version='0.1.0' WHERE origin_id=1")
        self.link(1);self.link(2,parent=1)
        for _ in range(220):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertTrue(any(origin==1 for origin,_ in self.data))
        installs=self.buffer.conn.execute('SELECT COUNT(*) FROM firmware_network_requests WHERE device_uid=? AND op=?',(UIDS[0],wire.INSTALL)).fetchone()[0]
        self.assertEqual(installs,0)
        helper=self.buffer.conn.execute('SELECT selected,running FROM firmware_network_jobs WHERE device_uid=?',(UIDS[0],)).fetchone()
        self.assertEqual(helper,(0,0))

    def check_relay_cellular_fallback(self, selected):
        self.prepare(selected=selected)
        self.link(1);self.link(2,parent=1)
        self.lora_data_lost.add(1)
        self.buffer.conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(180):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        paths=self.buffer.conn.execute('SELECT origin,via,path_json FROM firmware_network_jobs ORDER BY origin').fetchall()
        self.assertEqual(paths,[(1,'nbiot',json.dumps([1])),(2,'lora',json.dumps([255,1,2]))])
        originals=self.buffer.conn.execute('SELECT device_uid,body FROM firmware_network_requests WHERE op=? ORDER BY id',(wire.ORIGINAL,)).fetchall()
        self.assertEqual([(uid,struct.unpack_from('<H',body,4)[0]) for uid,body in originals],[(UIDS[0],index) for index in range(4)])
        self.assertTrue(any(origin==1 for origin,_ in self.data))
        relay_installs=self.buffer.conn.execute('SELECT COUNT(*) FROM firmware_network_requests WHERE device_uid=? AND op=?',(UIDS[0],wire.INSTALL)).fetchone()[0]
        self.assertEqual(relay_installs,int(UIDS[0] in selected))

    def test_selected_relay_keeps_cellular_fallback_when_child_uses_lora(self):
        self.check_relay_cellular_fallback(UIDS)

    def test_helper_relay_keeps_cellular_fallback_when_child_uses_lora(self):
        self.check_relay_cellular_fallback([UIDS[1]])

    def test_direct_route_retires_helper_without_losing_its_partial_image(self):
        self.prepare(selected=[UIDS[0]], auto_install=False)
        self.service.ser = None
        conn = self.buffer.conn
        with conn:
            conn.execute('''INSERT OR REPLACE INTO node_status(origin,last_seen,nbiot_flags,nbiot_updated,mqtt_seen)
                VALUES(2,0,3,?,?)''', (self.now, self.now))
            conn.execute('''INSERT INTO delivery_routes(origin,source,publisher,captured_ts,seq,observed_at,received_at,path_json)
                VALUES(1,'nbiot',2,?,1,?,?,?)''', (self.now, self.now, self.now, json.dumps([1, 2])))

        helper_uid = UIDS[1]
        for _ in range(35):
            self.step()
            helper = conn.execute('''SELECT xfer,bitmap,path_json FROM firmware_network_jobs
                WHERE campaign_id=? AND device_uid=?''', (self.cid, helper_uid)).fetchone()
            if helper and helper[1] == b'\x01':
                break
        self.assertIsNotNone(helper)
        xfer, bitmap, path = helper
        self.assertEqual((bitmap, json.loads(path)), (b'\x01', [2]))

        self.now += 1
        network.tick(self.service, self.directory, self.now)
        pending = conn.execute('''SELECT id,attempts FROM firmware_network_requests
            WHERE device_uid=? AND op=? AND state='pending' ''', (helper_uid, wire.ORIGINAL)).fetchone()
        self.assertIsNotNone(pending)
        request_id, attempts = pending
        self.assertEqual(attempts, 1)
        self.cellular.clear()

        self.service.ser = object()
        self.link(1)
        for _ in range(35):
            self.step()
            if any(origin == 255 for origin, _ in self.data):
                break
        self.assertTrue(any(origin == 255 for origin, _ in self.data))
        self.assertEqual(conn.execute('SELECT state,attempts FROM firmware_network_requests WHERE id=?',
                                      (request_id,)).fetchone(), ('cancelled', attempts))
        self.assertFalse(conn.execute('''SELECT 1 FROM firmware_network_requests WHERE device_uid=? AND id>?
            AND op IN (?,?,?,?,?,?)''', (helper_uid, request_id, wire.PROBE, wire.AUTHORIZE, wire.ORIGINAL,
                                       wire.MAP, wire.INSTALL, wire.SERVE)).fetchone())
        self.assertEqual(conn.execute('''SELECT xfer,bitmap,path_json FROM firmware_network_jobs
            WHERE campaign_id=? AND device_uid=?''', (self.cid, helper_uid)).fetchone(), (xfer, bitmap, '[]'))

        self.service.ser = None
        for _ in range(100):
            self.step()
            if any(origin == 2 for origin, _ in self.data):
                break
        self.assertTrue(any(origin == 2 for origin, _ in self.data))
        resumed = conn.execute('''SELECT xfer,verified,path_json FROM firmware_network_jobs
            WHERE campaign_id=? AND device_uid=?''', (self.cid, helper_uid)).fetchone()
        self.assertEqual(resumed, (xfer, 1, json.dumps([2])))
        accepted = conn.execute('''SELECT body FROM firmware_network_requests WHERE campaign_id=? AND device_uid=?
            AND op=? AND state='accepted' ORDER BY id''', (self.cid, helper_uid, wire.ORIGINAL)).fetchall()
        self.assertEqual([struct.unpack_from('<H', body, 4)[0] for (body,) in accepted], [0, 1, 2, 3])

    def test_offline_recipients_do_not_starve_connected_nodes_and_can_rejoin(self):
        devices={origin:f'{origin:012x}' for origin in range(1,13)}
        self.prepare(selected=list(devices.values()),devices=devices)
        for origin,uid in devices.items():
            self.link(origin)
            self.buffer.conn.execute('INSERT OR REPLACE INTO firmware_network_routes VALUES(?,?,?,?)',(uid,'lora',json.dumps([255,origin]),self.now-5))
        self.buffer.conn.commit()
        self.lora_unreachable.update(range(1,11))
        for _ in range(120):
            self.step()
            online=self.buffer.conn.execute('SELECT state FROM firmware_network_jobs WHERE origin>=11 ORDER BY origin').fetchall()
            if online==[('confirmed',),('confirmed',)]:
                break
        self.assertEqual(online,[('confirmed',),('confirmed',)])
        self.assertFalse(self.completed())
        self.assertFalse(self.buffer.conn.execute("SELECT 1 FROM firmware_network_jobs WHERE state='failed'").fetchone())
        self.service=types.SimpleNamespace(**{key:value for key,value in vars(self.service).items() if not key.startswith('_firmware_network_')})
        self.lora_unreachable.remove(1)
        self.link(1)
        for _ in range(150):
            self.step()
            state=self.buffer.conn.execute('SELECT state FROM firmware_network_jobs WHERE origin=1').fetchone()[0]
            if state=='confirmed':
                break
        self.assertEqual(state,'confirmed')

    def test_delayed_mesh_download_renews_permission_before_installing(self):
        self.prepare(selected=[UIDS[1]])
        self.link(1);self.link(2,parent=1)
        for _ in range(80):
            self.step()
            if sum(origin==1 for origin,_ in self.data)>=3:
                break
        self.assertGreaterEqual(sum(origin==1 for origin,_ in self.data),3)
        self.lora_data_lost.add(2)
        self.step(310)
        self.lora_data_lost.remove(2)
        for _ in range(100):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual(self.buffer.conn.execute('SELECT state FROM firmware_network_requests WHERE op=?',(wire.INSTALL,)).fetchall(),[('accepted',)])

    def hold_install_request(self):
        transmit=network._transmit
        def hold_install(service,now,cleanup_only=False,*,reserve=False):
            if self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE op=? AND state='pending'",(wire.INSTALL,)).fetchone():
                return False
            return transmit(service,now,cleanup_only,reserve=reserve)
        with patch.object(network,'_transmit',side_effect=hold_install):
            for _ in range(60):
                self.step()
                pending=self.buffer.conn.execute("SELECT id FROM firmware_network_requests WHERE op=? AND state='pending'",(wire.INSTALL,)).fetchone()
                if pending:
                    break
        self.assertIsNotNone(pending)
        return pending

    def test_queued_cellular_install_rechecks_version_before_first_send(self):
        self.prepare(selected=[UIDS[1]])
        self.service.ser = None
        with self.buffer.conn as conn:
            conn.execute('INSERT OR REPLACE INTO node_status(origin,last_seen,nbiot_flags,nbiot_updated,mqtt_seen) VALUES(?,0,?,?,?)',
                         (2, 3, self.now, self.now))
        pending = self.hold_install_request()
        with conn:
            conn.execute('INSERT OR REPLACE INTO node_catalog VALUES(2,?,?,?,?,0)',
                         ('1.0.0', 'Sensor', json.dumps({'device_uid': UIDS[1], 'boot_id': 1}), self.now))
        with conn:
            network._transmit(self.service, self.now + 1)
        self.assertEqual(conn.execute('SELECT state,attempts FROM firmware_network_requests WHERE id=?', pending).fetchone(),
                         ('cancelled', 0))
        self.assertFalse(self.cellular)
        self.service._firmware_network_started = False
        self.step(4)
        self.assertEqual(conn.execute('SELECT state FROM firmware_campaigns').fetchone()[0], 'paused')

    def test_queued_install_rechecks_permission_after_transmission_delay(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        pending = self.hold_install_request()
        until=self.buffer.conn.execute('SELECT auth_until FROM firmware_network_jobs WHERE origin=1').fetchone()[0]
        elapsed=int(until-self.now-250)
        self.now+=elapsed;self.ticks+=elapsed
        self.link(1)
        for _ in range(80):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertFalse(self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE op=? AND state='rejected'",(wire.INSTALL,)).fetchone())

    def test_manual_install_survives_authorization_renewal(self):
        self.prepare(selected=[UIDS[0]], auto_install=False)
        self.link(1)
        conn = self.buffer.conn
        for _ in range(80):
            self.step()
            job = conn.execute('SELECT id, state FROM fw_bcast WHERE target=1').fetchone()
            if job and job[1] == 'ready':
                break
        self.assertEqual(job[1], 'ready')
        self.assertFalse(conn.execute('SELECT 1 FROM firmware_network_requests WHERE op=?', (wire.INSTALL,)).fetchone())
        previous_lease = conn.execute('SELECT auth_until FROM firmware_network_jobs WHERE origin=1').fetchone()[0]
        elapsed = int(previous_lease - self.now) - network.INSTALL_LEASE_S - network.INSTALL_DELIVERY_MARGIN_S + 5
        self.assertGreater(elapsed, 0)
        self.now += elapsed
        self.ticks += elapsed
        self.link(1)
        conn.execute("UPDATE fw_bcast SET state='install_req' WHERE id=?", (job[0],))
        conn.commit()

        for _ in range(80):
            self.step()
            if self.completed():
                break
        self.assertEqual(conn.execute('SELECT state FROM fw_bcast WHERE id=?', (job[0],)).fetchone(), ('done',))
        self.assertEqual(conn.execute('SELECT state FROM firmware_network_requests WHERE op=?',
                                      (wire.INSTALL,)).fetchall(), [('accepted',)])

    def hold_install_in_transit(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        transmit=self.service._tx
        held=[]
        def capture(frame):
            body,_=protocol.identity_plain(frame,KEY)
            if frame[protocol.OFF_FRAME_TYPE]==wire.CONTROL and wire.decode(KEY,'ffffffffffff',body).op==wire.INSTALL:
                held.append(body)
                return True
            return transmit(frame)
        self.service._tx=capture
        for _ in range(60):
            self.step()
            if held:
                break
        self.service._tx=transmit
        self.assertEqual(len(held),1)
        return held[0]

    def test_install_rejected_after_in_transit_delay_renews_without_terminal_failure(self):
        held=self.hold_install_in_transit()
        until=self.buffer.conn.execute('SELECT auth_until FROM firmware_network_jobs WHERE origin=1').fetchone()[0]
        elapsed=int(until-self.now-250)
        self.now+=elapsed;self.ticks+=elapsed
        self.nodes[1].call(f'T {int(self.now)} {1000+self.ticks*1000} 32')
        self.output(1,self.nodes[1].call('C '+held.hex()+' 0'))
        self.assertEqual(self.buffer.conn.execute('SELECT state,auth_until FROM firmware_network_jobs WHERE origin=1').fetchone(),('verified',0))
        self.link(1)
        for _ in range(80):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual(self.buffer.conn.execute('SELECT state FROM firmware_network_requests WHERE op=? ORDER BY id',(wire.INSTALL,)).fetchall(),[('rejected',),('accepted',)])

    def test_invalid_install_with_sufficient_permission_remains_a_failure(self):
        held=wire.decode(KEY,'ffffffffffff',self.hold_install_in_transit())
        response=wire.encode(KEY,'ffffffffffff',wire.INSTALL|128,held.request_id,held.expires,held.uid,list(reversed(held.path)),bytes((wire.INVALID,)))
        self.assertTrue(network.receive(self.service,response,'lora',origin=1,now=self.now))
        self.assertEqual(self.buffer.conn.execute('SELECT state FROM firmware_network_jobs WHERE origin=1').fetchone(),('failed',))

    def test_cellular_recipients_receive_only_their_own_missing_originals(self):
        self.prepare()
        self.service.ser=None
        for origin in self.nodes:
            self.buffer.conn.execute('INSERT OR REPLACE INTO node_status(origin,last_seen,nbiot_flags,nbiot_updated,mqtt_seen) VALUES(?,0,3,?,?)',(origin,self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(120):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        requests=self.buffer.conn.execute('SELECT device_uid,body FROM firmware_network_requests WHERE op=? ORDER BY id',(wire.ORIGINAL,)).fetchall()
        self.assertCountEqual([(uid,struct.unpack_from('<H',body,4)[0]) for uid,body in requests],[(uid,index) for uid in UIDS for index in range(4)])

    def test_manual_check_has_a_finite_timeout_without_discarding_progress(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1);self.step(1)
        bid=self.buffer.conn.execute('SELECT bcast_id FROM firmware_campaign_jobs WHERE device_uid=?',(UIDS[0],)).fetchone()[0]
        self.buffer.conn.execute("INSERT INTO fw_check(bcast_id,origin,state,created_ts,updated_ts) VALUES(?,1,'checking',?,?)",(bid,self.now-91,self.now-91))
        self.buffer.conn.commit()
        network.tick(self.service,self.directory,self.now)
        self.assertEqual(self.buffer.conn.execute('SELECT state,result FROM fw_check WHERE bcast_id=?',(bid,)).fetchone(),('failed','no_response'))
        self.assertFalse(self.completed())

    def test_cellular_only_can_install_and_confirm_without_gateway_radio(self):
        self.prepare(selected=[UIDS[1]])
        self.service.ser = None
        self.buffer.conn.execute('INSERT OR REPLACE INTO node_status(origin,last_seen,nbiot_flags,nbiot_updated,mqtt_seen) VALUES(?,0,?,?,?)', (2, 3, self.now, self.now))
        self.buffer.conn.commit()
        for _ in range(180):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertFalse(any(origin == 255 for origin, _ in self.data))

    def test_exclusive_waits_for_every_known_emitter(self):
        self.prepare(selected=[UIDS[0]], exclusive=True)
        self.link(1)
        self.step(15)
        self.assertFalse(self.data)
        self.link(2)
        for _ in range(220):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.step(5)
        for node in self.nodes.values():
            self.assertEqual(node.call('S')[0][1].split()[0], '0')

    def test_pause_stops_new_bytes_and_revokes_distributors(self):
        self.prepare()
        self.link(1); self.link(2, parent=1)
        self.step(12)
        self.buffer.conn.execute("UPDATE firmware_campaigns SET state='paused' WHERE campaign_id=?", (self.cid,))
        self.buffer.conn.commit()
        previous = len(self.data)
        self.step(8)
        self.assertEqual(len(self.data), previous)
        self.assertFalse(self.completed())

    def test_pause_retries_revocation_after_route_loss_and_waits_for_receiver(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        conn = self.buffer.conn
        self.step()
        self.assertTrue(conn.execute('SELECT 1 FROM firmware_network_jobs WHERE device_uid=?',
                                     (UIDS[0],)).fetchone())
        with conn:
            conn.execute("UPDATE firmware_campaigns SET state='paused' WHERE campaign_id=?", (self.cid,))
            conn.execute("UPDATE firmware_network_jobs SET auth_until=0 WHERE device_uid=?", (UIDS[0],))
            conn.execute("UPDATE firmware_network_requests SET state='cancelled',sent_at=? WHERE op=?",
                         (self.now, wire.AUTHORIZE))
        self.assertTrue(network.modbus_waits_for_release(conn, UIDS[0], self.now))
        self.assertFalse(network.modbus_waits_for_release(conn, UIDS[1], self.now))
        with patch.object(network, 'route', return_value=None):
            network._cancel(self.service, self.cid, self.now)
        self.assertFalse(conn.execute("SELECT 1 FROM firmware_network_requests WHERE op=?", (wire.CANCEL,)).fetchone())
        network._cancel(self.service, self.cid, self.now)
        self.assertTrue(conn.execute("SELECT 1 FROM firmware_network_requests WHERE op=?", (wire.CANCEL,)).fetchone())
        with conn:
            conn.execute("UPDATE firmware_network_requests SET state='accepted',sent_at=? WHERE op=?",
                         (self.now, wire.CANCEL))
        self.assertTrue(network.modbus_waits_for_release(conn, UIDS[0], self.now+29))
        self.assertFalse(network.modbus_waits_for_release(conn, UIDS[0], self.now+30))

    def test_lora_download_finishes_via_cellular_without_resending_present_originals(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        for _ in range(35):
            self.step()
            if len(self.data)==2:
                break
        self.assertEqual(len(self.data),2)
        self.service.ser=None
        self.buffer.conn.execute('UPDATE node_status SET parent_id=NULL,nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(160):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        chunks=self.buffer.conn.execute('SELECT body FROM firmware_network_requests WHERE op=? ORDER BY id',(wire.ORIGINAL,)).fetchall()
        self.assertEqual([struct.unpack_from('<H',body,4)[0] for body, in chunks],[2,3])

    def test_silent_lora_link_falls_back_to_cellular_while_radio_remains_open(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        for _ in range(35):
            self.step()
            if len(self.data)==2:
                break
        self.assertEqual(len(self.data),2)
        self.lora_unreachable.add(1)
        self.buffer.conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(95):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertIsNotNone(self.service.ser)
        chunks=self.buffer.conn.execute('SELECT body FROM firmware_network_requests WHERE op=? ORDER BY id',(wire.ORIGINAL,)).fetchall()
        self.assertEqual([struct.unpack_from('<H',body,4)[0] for body, in chunks],[2,3])

    def test_cellular_supernode_supplies_a_lora_descendant_without_gateway_radio(self):
        self.prepare(selected=[UIDS[1]])
        self.service.ser=None
        self.buffer.conn.execute('INSERT OR REPLACE INTO node_status(origin,last_seen,nbiot_flags,nbiot_updated,mqtt_seen) VALUES(1,0,3,?,?)',(self.now,self.now))
        self.buffer.conn.execute('INSERT OR REPLACE INTO delivery_routes(origin,source,publisher,captured_ts,seq,observed_at,received_at,path_json) VALUES(?,?,?,?,?,?,?,?)',(2,'nbiot',1,self.now,1,self.now,self.now,json.dumps([2,1])))
        self.buffer.conn.commit()
        for _ in range(180):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertTrue(any(origin==1 for origin,_ in self.data))
        self.assertFalse(any(origin==255 for origin,_ in self.data))
        path=self.buffer.conn.execute('SELECT via,path_json FROM firmware_network_jobs WHERE device_uid=?',(UIDS[1],)).fetchone()
        self.assertEqual(path,('nbiot',json.dumps([1,2])))

    def test_lora_data_stall_uses_cellular_even_when_control_still_responds(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        self.lora_data_lost.add(1)
        self.buffer.conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(125):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertTrue(self.cellular or self.buffer.conn.execute('SELECT 1 FROM firmware_network_requests WHERE via=?',('nbiot',)).fetchone())

    def test_boot_confirmation_can_move_to_cellular_after_lora_install(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        for _ in range(80):
            self.step()
            if self.buffer.conn.execute("SELECT 1 FROM firmware_campaign_targets WHERE state='installing'").fetchone():
                break
        self.assertFalse(self.completed())
        self.lora_unreachable.add(1)
        self.buffer.conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(90):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual(self.buffer.conn.execute('SELECT COUNT(*) FROM firmware_network_requests WHERE op=?',(wire.INSTALL,)).fetchone()[0],1)

    def test_lora_boot_report_closes_the_matching_network_campaign(self):
        from gateway_service import GatewayService

        self.prepare(selected=[UIDS[0]])
        self.link(1)
        conn = self.buffer.conn
        for _ in range(80):
            self.step()
            if conn.execute("SELECT 1 FROM firmware_network_jobs WHERE state='installing'").fetchone():
                break
        self.assertFalse(self.completed())
        xfer, digest, version, previous = conn.execute('''SELECT b.xfer,b.sha256,b.version,r.report_id
            FROM fw_bcast b JOIN fw_report r ON r.xfer=b.xfer AND r.sha256=b.sha256 WHERE b.target=1''').fetchone()
        report_at = self.now + 2
        fixtures.identity.observe(conn, 1, UIDS[0], 2)
        conn.execute('UPDATE identity_bindings SET first_seen=? WHERE origin=1', (self.now-60,))
        gateway = types.SimpleNamespace(buf=self.buffer, net_id=1, max_ttl=16, sec_key=KEY,
            _next_gw_seq=lambda: 1, _gw_sec_ts=lambda: int(report_at), _queue_radio_reply=lambda *args: None)
        with patch('time.time', return_value=report_at):
            GatewayService.firmware_report(gateway, dict(origin_id=1, hop_src=1, fw_report_id=previous+1,
                fw_xfer=xfer, fw_sha256=digest, fw_phase=4, fw_cause=0, fw_missing=0, fw_total=0))
        self.assertEqual(conn.execute('SELECT state FROM fw_bcast').fetchone(), ('done',))

        with conn:
            conn.execute('UPDATE node_catalog SET fw_version=?,catalog_json=? WHERE origin_id=1',
                (version, json.dumps({'device_uid': UIDS[1], 'boot_id': 2})))
            network.reconcile(conn, self.directory, report_at+1)
            self.assertFalse(self.completed())
            conn.execute('UPDATE node_catalog SET catalog_json=? WHERE origin_id=1',
                (json.dumps({'device_uid': UIDS[0], 'boot_id': 2}),))
            network.reconcile(conn, self.directory, report_at+1)
            network.reconcile(conn, self.directory, report_at+2)

        self.assertTrue(self.completed())
        self.assertEqual(conn.execute('SELECT state,running FROM firmware_network_jobs WHERE device_uid=?',
            (UIDS[0],)).fetchone(), ('confirmed', 1))
        self.assertEqual(conn.execute('SELECT state,updated_at FROM firmware_campaign_targets').fetchone(),
            ('confirmed', report_at))
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM fw_event WHERE kind=? AND report_id=?',
            ('report', previous+1)).fetchone(), (1,))
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM firmware_network_requests WHERE op=?',
            (wire.INSTALL,)).fetchone(), (1,))

    def test_one_missing_recipient_does_not_block_a_healthy_shared_recipient(self):
        unsigned=fixtures.image_bytes()[:-68]+bytes(3840-len(fixtures.image_bytes()))
        image=fixtures.sign_image(unsigned)
        self.image.write_bytes(image)
        with patch.object(fixtures,'image_bytes',return_value=image):
            self.prepare()
        self.link(1);self.link(2)
        for _ in range(35):
            self.step()
            if len(self.data)==2:
                break
        self.lora_unreachable.add(1)
        for _ in range(100):
            self.step()
            state=self.buffer.conn.execute('SELECT state FROM firmware_campaign_targets WHERE device_uid=?',(UIDS[1],)).fetchone()[0]
            if state=='confirmed':
                break
        self.assertEqual(state,'confirmed')
        self.assertFalse(self.completed())
        self.assertFalse(self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE via='nbiot'").fetchone())

    def test_no_cellular_route_keeps_partial_progress_without_inventing_a_backup(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        for _ in range(35):
            self.step()
            if len(self.data)==2:
                break
        self.lora_unreachable.add(1)
        self.step(50)
        self.assertFalse(self.completed())
        self.assertFalse(self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE via='nbiot'").fetchone())
        self.assertFalse(self.buffer.conn.execute("SELECT 1 FROM firmware_campaign_targets WHERE state='failed'").fetchone())

    def test_pause_prevents_a_route_handover_from_restarting_transfer(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        self.step(3)
        self.lora_unreachable.add(1)
        self.buffer.conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.execute("UPDATE firmware_campaigns SET state='paused' WHERE campaign_id=?",(self.cid,))
        self.buffer.conn.commit()
        previous=len(self.data)
        self.step(45)
        self.assertEqual(len(self.data),previous)
        self.assertFalse(self.buffer.conn.execute('SELECT 1 FROM firmware_network_requests WHERE via=? AND op IN (?,?,?)',('nbiot',wire.AUTHORIZE,wire.ORIGINAL,wire.INSTALL)).fetchone())

    def test_cellular_loss_can_resume_over_lora_with_only_missing_originals(self):
        self.prepare(selected=[UIDS[0]])
        self.buffer.conn.execute('INSERT OR REPLACE INTO node_status(origin,last_seen,nbiot_flags,nbiot_updated,mqtt_seen) VALUES(1,0,3,?,?)',(self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(35):
            self.step()
            if self.buffer.conn.execute("SELECT COUNT(*) FROM firmware_network_requests WHERE op=? AND state='accepted'",(wire.ORIGINAL,)).fetchone()[0]==2:
                break
        self.service.mqtt.connected=False
        self.link(1)
        for _ in range(80):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual([struct.unpack_from('<H',body,4)[0] for origin,body in self.data if origin==255],[2,3])

    def test_gateway_restart_preserves_the_failed_route_and_download_map(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        for _ in range(35):
            self.step()
            if len(self.data)==2:
                break
        self.lora_unreachable.add(1)
        self.buffer.conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(45):
            self.step()
            if self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE via='nbiot'").fetchone():
                break
        self.assertTrue(self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE state='unanswered'").fetchone())
        self.service=types.SimpleNamespace(**{key:value for key,value in vars(self.service).items() if not key.startswith('_firmware_network_')})
        for _ in range(80):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        chunks=self.buffer.conn.execute('SELECT body FROM firmware_network_requests WHERE op=? ORDER BY id',(wire.ORIGINAL,)).fetchall()
        self.assertEqual([struct.unpack_from('<H',body,4)[0] for body, in chunks],[2,3])

    def test_resume_does_not_count_a_long_pause_as_a_stalled_radio(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        for _ in range(35):
            self.step()
            if len(self.data)==2:
                break
        self.buffer.conn.execute("UPDATE firmware_campaigns SET state='paused' WHERE campaign_id=?",(self.cid,))
        self.buffer.conn.commit()
        self.step(100)
        self.link(1)
        self.buffer.conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.execute("UPDATE firmware_campaigns SET state='scheduled' WHERE campaign_id=?",(self.cid,))
        self.buffer.conn.commit()
        for _ in range(80):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertFalse(self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE via='nbiot' AND op IN (?,?)",(wire.AUTHORIZE,wire.ORIGINAL)).fetchone())

    def test_paused_campaign_resumes_same_image_and_bitmap_after_verified_renumbering(self):
        uid, replacement = UIDS[0], '000000000003'
        self.prepare(selected=[uid], exclusive=True)
        self.link(1); self.link(2)
        for _ in range(45):
            self.step()
            if len(self.data) == 2:
                break
        self.assertEqual(len(self.data), 2)
        node = self.nodes[1]
        self.assertEqual(node.call('S')[0][1].split()[1], '2')
        conn = self.buffer.conn
        xfer = conn.execute('SELECT xfer FROM firmware_network_jobs WHERE campaign_id=?', (self.cid,)).fetchone()[0]
        with patch.object(network, '_radio_group', return_value=False):
            with transaction(conn):
                self.assertTrue(network._request(self.service, self.cid, uid, 1, wire.MAP, struct.pack('<IB', xfer, 0), self.now))
            self.step(2)
        self.assertEqual(conn.execute('SELECT bitmap FROM firmware_network_jobs WHERE campaign_id=?', (self.cid,)).fetchone()[0], b'\x03')
        with conn:
            conn.execute("UPDATE firmware_campaigns SET state='paused' WHERE campaign_id=?", (self.cid,))
        self.step(8)
        self.assertTrue(network._request(self.service, self.cid, uid, 1, wire.MAP, struct.pack('<IB', xfer, 0), self.now))
        stale = conn.execute('SELECT MAX(id) FROM firmware_network_requests').fetchone()[0]
        with conn:
            conn.execute('UPDATE identity_bindings SET origin=3,boot=2 WHERE origin=1 AND uid=?', (uid,))
            fixtures.identity.observe(conn, 1, replacement, 1)
            conn.execute('DELETE FROM firmware_network_routes WHERE device_uid=?', (uid,))
            conn.execute('DELETE FROM node_status WHERE origin=1')
            conn.execute('DELETE FROM node_catalog WHERE origin_id=1')
        self.nodes[3] = self.nodes.pop(1)
        self.node_uids[3] = self.node_uids.pop(1)
        self.assertEqual(node.call('U 3'), [('H', '1')])
        self.link(3)
        node.call('P 2 3 255')
        self.step()
        self.assertEqual(conn.execute('SELECT origin,xfer,bitmap,path_json FROM firmware_network_jobs WHERE campaign_id=?',
                                      (self.cid,)).fetchone(), (3, xfer, b'\x03', '[]'))
        self.assertEqual(conn.execute('SELECT node_id,missing FROM fw_bcast_map WHERE node_id=3').fetchone(), (3, 2))
        self.assertEqual(conn.execute('SELECT target FROM fw_bcast').fetchone()[0], 3)
        self.assertEqual(conn.execute('SELECT origin FROM firmware_network_members WHERE device_uid=?', (uid,)).fetchone()[0], 3)
        self.assertEqual(conn.execute('SELECT state,attempts FROM firmware_network_requests WHERE id=?', (stale,)).fetchone(), ('cancelled', 0))
        self.assertEqual(len(self.data), 2)

        # El número reutilizado requiere su propia reserva en la ventana protegida.
        self.nodes[1] = self.Node(self.fixture.exe, 1, replacement, 'ffffffffffff')
        self.addCleanup(self.nodes[1].close)
        self.node_uids[1] = replacement
        self.link(1); self.link(2)
        with conn:
            conn.execute("UPDATE firmware_campaigns SET state='scheduled' WHERE campaign_id=?", (self.cid,))
        for _ in range(150):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual([struct.unpack_from('<IH', body) for _, body in self.data], [(xfer, i) for i in range(4)])
        self.assertEqual(conn.execute('SELECT initial_origin FROM firmware_campaign_targets').fetchone()[0], 1)
        self.assertFalse(conn.execute('SELECT 1 FROM firmware_network_jobs WHERE device_uid=?', (replacement,)).fetchone())

    def test_exhausted_gateway_airtime_budget_uses_cellular_without_forcing_radio(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        self.service.duty.fits=lambda *args,**kwargs:False
        self.buffer.conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',(self.now,self.now))
        self.buffer.conn.commit()
        for _ in range(80):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual(self.data,[])
        self.assertTrue(self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE state='blocked' AND attempts=0").fetchone())

    def test_direct_lora_waits_for_airtime_without_polling_an_unchanged_bitmap(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        conn = self.buffer.conn
        self.step(2)
        xfer, checked_at = conn.execute('SELECT xfer,checked_at FROM firmware_network_jobs').fetchone()
        self.assertGreater(checked_at, 0)
        self.service.duty.fits = lambda now, toa_ms, headroom_ms=0: headroom_ms == 0
        for _ in range(11):
            self.link(1)
            with transaction(conn):
                conn.execute('UPDATE node_status SET nbiot_flags=3,nbiot_updated=?,mqtt_seen=? WHERE origin=1',
                             (self.now, self.now))
            self.step(30)
            with transaction(conn):
                network.firmware_incidents.poll(conn, now=self.now, service=self.service)
        self.assertEqual(self.data, [])
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM firmware_network_requests WHERE op=?', (wire.MAP,)).fetchone()[0], 1)
        self.assertEqual(conn.execute('SELECT checked_at,via,last_data_batch_at FROM firmware_network_jobs').fetchone(),
                         (checked_at, 'lora', 0))
        self.assertIsNone(conn.execute("SELECT 1 FROM firmware_campaign_incidents WHERE code='transfer_stalled'").fetchone())

        self.service.duty.fits = lambda *args, **kwargs: True
        for _ in range(40):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual([struct.unpack_from('<IH', body) for _, body in self.data], [(xfer, index) for index in range(4)])

    def test_lora_map_respects_reserved_airtime_before_a_download(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1)
        self.service.duty.fits = lambda now, toa_ms, headroom_ms=0: headroom_ms == 0
        self.step(8)
        conn = self.buffer.conn
        self.assertEqual(conn.execute('SELECT attempts,sent_at,state FROM firmware_network_requests WHERE op=?', (wire.MAP,)).fetchall(), [(0, 0, 'pending')])
        self.assertEqual(self.data, [])

        self.service.duty.fits = lambda *args, **kwargs: True
        for _ in range(80):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())
        self.assertEqual([struct.unpack_from('<H', body, 4)[0] for _, body in self.data], list(range(4)))

    def test_blocked_radio_queue_allows_cellular_progress_then_resumes_radio(self):
        devices={origin:f'{origin:012x}' for origin in range(1,18)}
        self.prepare(selected=list(devices.values()),devices=devices)
        for origin in range(1,17):
            self.link(origin)
        self.buffer.conn.execute('INSERT OR REPLACE INTO node_status(origin,last_seen,nbiot_flags,nbiot_updated,mqtt_seen) VALUES(17,0,3,?,?)',(self.now,self.now))
        self.buffer.conn.commit()
        self.service.duty.fits=lambda *args,**kwargs:False
        with patch.object(self.service,'_tx',wraps=self.service._tx) as radio, patch.object(self.service.mqtt,'publish_command',wraps=self.service.mqtt.publish_command) as cellular:
            for _ in range(120):
                previous=cellular.call_count
                self.step()
                self.assertLessEqual(cellular.call_count-previous,1)
                state=self.buffer.conn.execute('SELECT state FROM firmware_network_jobs WHERE origin=17').fetchone()[0]
                if state=='confirmed':
                    break
            self.assertEqual(state,'confirmed')
            radio.assert_not_called()
        self.assertFalse(self.completed())
        self.assertEqual(self.buffer.conn.execute("SELECT COUNT(*) FROM firmware_network_requests WHERE via='lora' AND state='pending' AND sent_at=0 AND attempts=0").fetchone()[0],16)
        self.assertFalse(self.buffer.conn.execute("SELECT 1 FROM firmware_network_requests WHERE via='lora' AND attempts>0").fetchone())
        self.assertEqual(self.buffer.conn.execute('SELECT COUNT(*) FROM firmware_network_jobs WHERE origin<17 AND bitmap=?',(bytes(1),)).fetchone()[0],16)
        self.service.duty.fits=lambda *args,**kwargs:True
        for origin in range(1,17):
            self.link(origin)
        for _ in range(300):
            self.step()
            if self.completed():
                break
        self.assertTrue(self.completed())

    def test_radio_receive_guard_keeps_radio_quiet_without_blocking_cellular(self):
        self.prepare()
        self.assertTrue(network._request(self.service,self.cid,UIDS[0],1,wire.PROBE,b'',self.now,destination=('lora',[255,1])))
        self.assertTrue(network._request(self.service,self.cid,UIDS[1],2,wire.PROBE,b'',self.now,destination=('nbiot',[2])))
        self.service.radio_tx_available_at=130
        with patch.object(network.time,'monotonic',return_value=100), patch.object(self.service,'_tx',wraps=self.service._tx) as radio:
            self.assertTrue(network._transmit(self.service,self.now))
            radio.assert_not_called()
        self.assertEqual(len(self.cellular),1)
        self.assertEqual(self.buffer.conn.execute("SELECT attempts,sent_at FROM firmware_network_requests WHERE via='lora'").fetchone(),(0,0))
        with patch.object(network.time,'monotonic',return_value=131), patch.object(self.service,'_tx',wraps=self.service._tx) as radio:
            self.assertTrue(network._transmit(self.service,self.now+1))
            radio.assert_called_once()

    def test_progress_clock_upgrade_preserves_existing_download_and_identity(self):
        self.prepare(selected=[UIDS[0]])
        self.link(1);self.step(1)
        columns='device_uid,source_uid,xfer,bitmap,via,path_json,auth_until'
        before=self.buffer.conn.execute('SELECT '+columns+' FROM firmware_network_jobs').fetchall()
        self.buffer.conn.execute('ALTER TABLE firmware_network_jobs DROP COLUMN progress_at')
        network.initialize(self.buffer.conn)
        self.assertEqual(self.buffer.conn.execute('SELECT '+columns+' FROM firmware_network_jobs').fetchall(),before)
        self.assertEqual(self.buffer.conn.execute('SELECT progress_at FROM firmware_network_jobs').fetchone(),(0,))

    def test_capacity_loss_stops_distribution_releases_everyone_and_notifies_once(self):
        self.prepare(exclusive=True, fast=True)
        self.link(1);self.link(2)
        for _ in range(35):
            self.step()
            if self.data:
                break
        self.assertTrue(self.data)
        self.output(1,self.nodes[1].call(f'T {int(self.now)} {1000+self.ticks*1000} 4'))
        previous=len(self.data)
        self.step(12)
        self.assertEqual(len(self.data),previous)
        self.assertIsNone(self.service._firmware_fast_campaign)
        self.assertFalse(self.completed())
        notices=self.buffer.conn.execute("SELECT COUNT(*) FROM firmware_campaign_notices WHERE code='radio_reservation_lost'").fetchone()[0]
        self.assertEqual(notices,1)
        self.assertEqual(self.nodes[2].call('S')[0][1].split()[0],'0')
        states=self.buffer.conn.execute('SELECT state FROM firmware_campaign_targets WHERE campaign_id=?',(self.cid,)).fetchall()
        self.assertNotIn(('receiving',),states)


if __name__ == '__main__':
    unittest.main()
