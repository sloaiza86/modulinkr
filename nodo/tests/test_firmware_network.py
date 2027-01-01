"""Continuidad, autenticación, fuentes activas y reserva con los módulos reales."""
from pathlib import Path
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest

from firmware_test_runtime import RUNTIME, release_fixture

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'gateway/service'))
import firmware_network_wire as wire

KEY = bytes(range(16))
DEPLOYMENT, DEVICE = '1020304050ff', '102030405001'
NOW = 1800000000


class Node:
    def __init__(self, exe, address=1, uid=DEVICE, deployment=DEPLOYMENT, key=KEY):
        self.process = subprocess.Popen([str(exe), str(address), deployment, uid, key.hex()], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.uid, self.address, self.serial = uid, address, 0

    def call(self, text):
        self.process.stdin.write(text+'\n'); self.process.stdin.flush()
        result = []
        while True:
            line = self.process.stdout.readline().strip()
            if line == 'END':
                return result
            if not line:
                raise AssertionError('Firmware fixture closed unexpectedly')
            if line.startswith(('R ', 'D ', 'S ', 'H ', 'M ')):
                result.append((line[0], line[2:]))

    def command(self, op, body=b'', until=NOW+600, path=None, raw=None):
        self.serial += 1
        raw = raw or wire.encode(KEY, DEPLOYMENT, op, self.serial, until, self.uid, path or [self.address], body)
        return self.call('C '+raw.hex()+' 1')

    def response(self, result):
        responses = [wire.decode(KEY, DEPLOYMENT, bytes.fromhex(value)) for kind, value in result if kind == 'R']
        return responses[-1] if responses else None

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=5)
        self.process.stdout.close()


class FirmwareNetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls, release_key=None):
        cls.tmp = tempfile.TemporaryDirectory(prefix='firmware network ')
        root = Path(cls.tmp.name)
        (root/'runtime.h').write_text(RUNTIME)
        source=(ROOT/'nodo/src/main.cpp').read_text()
        routes=[]
        for signature in ('bool emitFirmwareNetwork(const uint8_t* wire,size_t length)', 'bool incomingCellularFirmware(JsonDocument& doc)', 'void handleFirmwareNetworkFrame(const LoraP2P::RxFrame& f)', 'void fwResultTick(uint32_t now)'):
            start=source.index(signature+' {')
            routes.append(source[start:source.index('\n}',start)+2])
        (root/'main_firmware_routes.h').write_text('\n'.join(routes))
        for name in ['Arduino.h', 'LittleFS.h', 'esp_partition.h', 'esp_ota_ops.h', 'esp_timer.h', 'mbedtls/md.h']:
            path = root/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('#include "runtime.h"\n')
        sign, crypto_flags = release_fixture(root, release_key)
        cls.image = sign(bytes(index % 251 for index in range(285)))
        json = Path(os.environ.get('ARDUINOJSON_INCLUDE', ROOT/'nodo/.pio/libdeps/atom-lite/ArduinoJson/src'))
        cls.exe = root/'firmware_network_test'
        subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-Wno-deprecated-declarations',
            '-I', str(root), '-I', str(json), '-I', str(ROOT/'nodo/src'), str(Path(__file__).with_name('firmware_network_fixture.cpp')),
            *[str(ROOT/'nodo/src'/name) for name in ['fwota.cpp', 'fwbcast.cpp', 'firmware_network.cpp']],
            *crypto_flags, '-o', str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.node = Node(self.exe)
        self.addCleanup(self.node.close)
        self.sha = hashlib.sha256(self.image).digest()

    def authorize(self, xfer=42, source=DEPLOYMENT, origin=255, flags=1, path=None):
        body = struct.pack('<II', xfer, len(self.image))+self.sha+bytes.fromhex(source)+bytes((origin, flags))+struct.pack('<I', 36000)+b'0.0.2+000000000002'
        response = self.node.response(self.node.command(wire.AUTHORIZE, body,path=path))
        self.assertEqual(response.body[0], wire.ACCEPTED)
        return response

    def fragment(self, index, xfer=42):
        return self.node.response(self.node.command(wire.ORIGINAL, struct.pack('<IH', xfer, index)+self.image[index*160:(index+1)*160]))

    def bitmap(self, xfer=42):
        response = self.node.response(self.node.command(wire.MAP, struct.pack('<IB', xfer, 0)))
        self.assertEqual(response.body[0], wire.ACCEPTED)
        return response.body[9:]

    def test_signed_control_agrees_with_python_and_rejects_tampering(self):
        raw = wire.encode(KEY, DEPLOYMENT, wire.PROBE, 1, NOW+600, DEVICE, [1])
        response = self.node.response(self.node.command(wire.PROBE, raw=raw))
        self.assertEqual(response.uid, DEVICE)
        self.assertEqual(response.body[:3], bytes((wire.ACCEPTED, 1, 7)))
        changed = bytearray(raw); changed[10] ^= 1
        self.assertEqual(self.node.command(wire.PROBE, raw=bytes(changed)), [])

    def test_image_limits_and_last_fragment_fit_device_partition(self):
        maximum=1280*1024
        def offer(size):
            body=struct.pack('<II',42,size)+self.sha+bytes.fromhex(DEPLOYMENT)+bytes((255,1))+struct.pack('<I',36000)+b'0.0.2+000000000002'
            return self.node.response(self.node.command(wire.AUTHORIZE,body)).body[0]
        self.node.call(f'Z {maximum}')
        self.assertEqual(offer(maximum+1),wire.INVALID)
        self.node.call('Z 256')
        self.assertEqual(offer(len(self.image)),wire.NO_IMAGE)
        self.node.call(f'Z {maximum}')
        self.assertEqual(offer(maximum),wire.ACCEPTED)
        response=self.node.response(self.node.command(wire.ORIGINAL,struct.pack('<IH',42,8191)+bytes(160)))
        self.assertEqual(response.body[0],wire.ACCEPTED)
        page=self.node.response(self.node.command(wire.MAP,struct.pack('<IB',42,10)))
        self.assertEqual(struct.unpack_from('<H',page.body,5)[0],8192)
        self.assertEqual(page.body[7:9],bytes((10,11)))
        self.assertEqual(page.body[9:],bytes(63)+b'\x80')

    def test_lora_to_cellular_resume_new_session_and_power_cut(self):
        self.authorize(source='102030405002', origin=2)
        body = struct.pack('<IH', 42, 1)+self.image[160:320]
        self.node.call('D 102030405002 '+body.hex())
        self.assertEqual(self.bitmap(), b'\x02')
        self.node.call('B')
        self.authorize(xfer=43)
        self.assertEqual(self.bitmap(43), b'\x02')
        self.assertEqual(self.fragment(0, 43).body[0], wire.ACCEPTED)
        self.assertEqual(self.fragment(2, 43).body[0], wire.ACCEPTED)
        self.assertEqual(self.bitmap(43), b'\x07')

    def test_usb_restart_persists_dirty_lora_fragments_and_skips_clean_flash(self):
        self.node.call('FAIL 1')
        self.assertEqual(self.node.call('U 1'), [('H', '1')])
        self.node.call('FAIL 0')
        self.authorize()
        data = struct.pack('<IH', 42, 1) + self.image[160:320]
        self.node.call(f'D {DEPLOYMENT} {data.hex()}')
        self.assertEqual(self.node.call('S')[0][1].split()[1], '2')
        self.node.call('FAIL 1')
        self.assertEqual(self.node.call('U 2'), [('H', '0')])
        self.assertEqual(self.node.call('S')[0][1].split()[1], '2')
        self.node.call('FAIL 0')
        self.assertEqual(self.node.call('U 2'), [('H', '1')])
        self.node.address = 2
        self.authorize()
        self.assertEqual(self.bitmap(), b'\x02')
        self.node.call('FAIL 1')
        self.assertEqual(self.node.call('U 3'), [('H', '1')])

    def test_wrong_source_short_data_and_conflicting_duplicate_are_rejected(self):
        self.authorize()
        body = struct.pack('<IH', 42, 0)+self.image[:160]
        self.node.call('D 102030405099 '+body.hex())
        self.assertEqual(self.bitmap(), b'\x00')
        self.assertEqual(self.fragment(0).body[0], wire.ACCEPTED)
        conflict = body[:-1]+bytes((body[-1] ^ 1,))
        self.assertEqual(self.node.response(self.node.command(wire.ORIGINAL, conflict)).body[0], wire.INVALID)
        self.assertEqual(self.bitmap(), b'\x01')
        self.assertEqual(self.node.response(self.node.command(wire.ORIGINAL, body[:-1])).body[0], wire.INVALID)

    def test_persistent_map_is_required_before_cellular_ack(self):
        self.authorize()
        self.node.call('FAIL 1')
        self.assertNotEqual(self.fragment(0).body[0], wire.ACCEPTED)
        self.node.call('FAIL 0')

    def test_fast_authorization_requires_active_exclusive_lease(self):
        body = struct.pack('<II', 42, len(self.image)) + self.sha + bytes.fromhex(DEPLOYMENT)
        for flags in (5, 7):
            auth = body + bytes((255, flags)) + struct.pack('<I', 36000) + b'0.0.2+000000000002'
            self.assertEqual(self.node.response(self.node.command(wire.AUTHORIZE, auth)).body[0], wire.INVALID)
        reservation = struct.pack('<IIB', 9, NOW+3600, 1)
        for op in (wire.PREPARE, wire.ACTIVATE):
            self.assertEqual(self.node.response(self.node.command(op, reservation)).body[0], wire.ACCEPTED)
        self.authorize(flags=7)
        self.node.command(wire.RELEASE, struct.pack('<I', 9))
        self.assertEqual(self.fragment(0).body[0], wire.EXPIRED)

    def test_reserved_radio_expires_and_capacity_breaks_it(self):
        body = struct.pack('<IIB', 9, NOW+3600, 1)
        self.assertEqual(self.node.response(self.node.command(wire.PREPARE, body[:-1])).body[0], wire.INVALID)
        self.assertEqual(self.node.response(self.node.command(wire.ACTIVATE, body)).body[0], wire.INVALID)
        self.assertEqual(self.node.response(self.node.command(wire.PREPARE, body)).body[0], wire.ACCEPTED)
        self.assertEqual(self.node.response(self.node.command(wire.ACTIVATE, body)).body[0], wire.ACCEPTED)
        self.assertEqual(self.node.call('S')[0][1].split()[0], '1')
        self.node.call(f'T {NOW+1} 2000 4')
        self.node.call(f'T {NOW+20} 22000 4')
        self.assertEqual(self.node.call('S')[0][1].split()[0], '0')
        self.assertEqual(self.node.response(self.node.command(wire.PREPARE, body, until=NOW+600)).body[0], wire.CAPACITY)

    def test_first_lora_report_and_retries_until_ack_across_wrap(self):
        for start in (1000, 30 * 86400000, 2**32 - 30000, 2**32 + 1000):
            with self.subTest(start=start):
                node = Node(self.exe)
                self.addCleanup(node.close)
                first = node.call(f'REPORT {start} start')
                self.assertEqual([kind for kind, _ in first], ['H'])
                self.assertEqual(node.call(f'REPORT {start+59999} tick'), [])
                self.assertEqual(node.call(f'REPORT {start+60000} tick'), first)
                self.assertEqual(node.call(f'REPORT {start+120000} ack'), [])
                self.assertEqual(node.call(f'REPORT {start+180000} tick'), [])

    def test_route_announcement_and_retries_after_long_uptime(self):
        self.authorize()
        start = 2**32 - 15000
        self.node.call(f'T {NOW} {start} 128')
        self.node.call('P 2 1 2')
        report = self.node.response(self.node.call(f'T {NOW} {start} 128'))
        self.assertEqual(report.path, [1, 2])
        self.assertEqual(self.node.call(f'T {NOW+29} {start+29999} 128'), [])
        retry = self.node.response(self.node.call(f'T {NOW+30} {start+30000} 128'))
        self.assertEqual(report.body, retry.body)
        self.node.command(wire.REPORT_ACK, report.body[1:9])
        self.assertEqual(self.node.call(f'T {NOW+60} {start+60000} 128'), [])
        self.assertEqual(self.node.call('S')[0][1].split()[-1], '1')
        self.node.call(f'T {NOW+2592000} {start+2592000000} 128')
        self.assertEqual(self.node.call('S')[0][1].split()[-1], '0')

    def test_released_radio_does_not_suspend_sampling_again_after_half_a_clock_cycle(self):
        body = struct.pack('<IIB', 9, NOW+3600, 1)
        for reason in ('control', 'release', 'capacity', 'timeout', 'restart', 'cancel'):
            with self.subTest(reason=reason):
                node = Node(self.exe)
                self.addCleanup(node.close)

                def exclusive(ms, slots=128):
                    node.call(f'T {NOW + (ms - 1000) // 1000} {ms} {slots}')
                    return node.call('S')[0][1].split()[0] == '1'

                if reason != 'control':
                    for op in (wire.PREPARE, wire.ACTIVATE):
                        self.assertEqual(node.response(node.command(op, body)).body[0], wire.ACCEPTED)
                    self.assertTrue(exclusive(1000))
                if reason == 'release':
                    self.assertEqual(node.response(node.command(wire.RELEASE, body[:4])).body[0], wire.ACCEPTED)
                    self.assertTrue(exclusive(1036))
                    self.assertFalse(exclusive(1037))
                elif reason == 'capacity':
                    exclusive(1000, slots=4)
                elif reason == 'restart':
                    node.call('B')
                elif reason == 'cancel':
                    image = struct.pack('<II', 42, len(self.image)) + self.sha + bytes.fromhex(DEPLOYMENT)
                    image += bytes((255, 1)) + struct.pack('<I', 36000)
                    self.assertEqual(node.response(node.command(wire.AUTHORIZE, image)).body[0], wire.ACCEPTED)
                    self.assertEqual(node.response(node.command(wire.CANCEL, struct.pack('<I', 42))).body[0], wire.ACCEPTED)
                exclusive(602000)
                for ms in (603000, 30*86400000, 0xffffffff, 2**32 + 1000, 2**32 + 604000):
                    with self.subTest(elapsed_ms=ms):
                        self.assertFalse(exclusive(ms))

    def test_cancel_rejects_previous_authorization(self):
        body = struct.pack('<II', 42, len(self.image))+self.sha+bytes.fromhex(DEPLOYMENT)+bytes((255, 1))+struct.pack('<I', 36000)
        raw = wire.encode(KEY, DEPLOYMENT, wire.AUTHORIZE, 1, NOW+600, DEVICE, [1], body)
        self.node.command(wire.AUTHORIZE, raw=raw)
        self.node.command(wire.CANCEL, struct.pack('<I', 42))
        self.assertEqual(self.node.command(wire.AUTHORIZE, raw=raw), [])
        self.assertEqual(self.fragment(0).body[0], wire.EXPIRED)

    def test_rebooted_reservation_stays_quiet_without_clock_then_releases_locally(self):
        body=struct.pack('<IIB',9,NOW+3600,1)
        self.node.command(wire.PREPARE,body)
        self.node.command(wire.ACTIVATE,body)
        self.node.call('B')
        self.node.call('T 0 2000 32')
        self.assertEqual(self.node.call('S')[0][1].split()[0],'1')
        self.node.call('T 0 602000 32')
        self.node.call('T 0 603000 32')
        self.assertEqual(self.node.call('S')[0][1].split()[0],'0')

    def test_storage_failure_releases_radio_and_reports_the_real_cause(self):
        body=struct.pack('<IIB',9,NOW+3600,1)
        self.node.command(wire.PREPARE,body)
        self.node.command(wire.ACTIVATE,body)
        self.node.call('O 0')
        results=self.node.call(f'T {NOW+1} 2000 32')
        response=self.node.response(results)
        self.assertEqual(response.body,b'\x03')
        self.node.call(f'T {NOW+2} 3000 32')
        self.assertEqual(self.node.call('S')[0][1].split()[0],'0')

    def test_paged_map_survives_reboot_and_announces_an_alternate_reply_route(self):
        self.node.call('Z 262144')
        self.image=bytes(index%251 for index in range(770*160))
        self.sha=hashlib.sha256(self.image).digest()
        self.authorize()
        self.assertEqual(self.fragment(768).body[0],wire.ACCEPTED)
        response=self.node.response(self.node.command(wire.MAP,struct.pack('<IB',42,1)))
        self.assertEqual(response.body[9:],b'\x01')
        self.node.call('B')
        self.authorize(xfer=43)
        response=self.node.response(self.node.command(wire.MAP,struct.pack('<IB',43,1)))
        self.assertEqual(response.body[9:],b'\x01')
        self.node.call('P 2 1 2')
        response=self.node.response(self.node.call(f'T {NOW+1} 2000 32'))
        self.assertEqual(response.path,[1,2])
        self.assertEqual(response.uid,DEVICE)

    def test_main_relay_forwards_only_authenticated_explicit_hops(self):
        raw=wire.encode(KEY,DEPLOYMENT,wire.PROBE,1,NOW+600,'102030405003',[255,1,3])
        def frame(hop=255,origin=255,dest=3,ttl=2,body=raw):
            return self.node.call(f'F {hop} 1 {origin} {dest} {ttl} {wire.CONTROL} {DEPLOYMENT} {body.hex()}')
        output=frame()
        self.assertEqual(output,[('H',f'3 3 {wire.CONTROL} 1 {raw.hex()}')])
        self.assertEqual(frame(hop=2),[])
        self.assertEqual(frame(origin=2),[])
        self.assertEqual(frame(dest=2),[])
        self.assertEqual(frame(ttl=0),[])
        self.assertEqual(frame(body=raw[:-1]+bytes((raw[-1]^1,))),[])
        self.node.call('G 0 1 1')
        self.assertEqual(frame(),[])

    def test_main_supernode_bridges_signed_control_and_identity_bound_result(self):
        target='102030405002'
        raw=wire.encode(KEY,DEPLOYMENT,wire.PROBE,1,NOW+600,target,[1,2])
        envelope=dict(schema_version='4.0',kind='firmware',deployment_id=DEPLOYMENT,origin=255,body=raw.hex())
        self.assertEqual(self.node.call('N '+json.dumps(envelope)),[('H',f'2 2 {wire.CONTROL} 2 {raw.hex()}')])
        envelope['deployment_id']='2020304050ff'
        self.assertEqual(self.node.call('N '+json.dumps(envelope)),[])
        reply=wire.encode(KEY,DEPLOYMENT,wire.PROBE|128,1,NOW+600,target,[2,1],b'\x00\x01\x07\x20\x00')
        results=self.node.call(f'F 2 1 2 1 1 {wire.RESULT} {target} {reply.hex()}')
        self.assertEqual(len(results),1)
        published=json.loads(results[0][1])
        self.assertEqual(published['deployment_id'],DEPLOYMENT)
        self.assertEqual(published['body'],reply.hex())
        self.assertEqual(published['origin'],2)
        self.assertEqual(self.node.call(f'F 2 1 2 1 1 {wire.RESULT} {DEVICE} {reply.hex()}'),[])

    def test_installed_image_can_become_a_distributor_after_boot_confirmation(self):
        self.authorize()
        for index in range(3):
            self.assertEqual(self.fragment(index).body[0], wire.ACCEPTED)
        self.assertEqual(self.fragment(2).body[0],wire.ACCEPTED)
        self.node.command(wire.INSTALL, struct.pack('<I', 42)+self.sha)
        reports = self.node.call(f'T {NOW+1} 2000 32')
        report = next(wire.decode(KEY, DEPLOYMENT, bytes.fromhex(value)) for kind, value in reports if kind == 'R')
        report_id, xfer = struct.unpack_from('<II', report.body, 1)
        self.node.command(wire.REPORT_ACK, struct.pack('<II', report_id, xfer))
        self.node.call(f'T {NOW+2} 3000 32')
        response = self.authorize()
        self.assertEqual(response.body, b'\x00\x01\x01')
        self.node.command(wire.SERVE, struct.pack('<IHH', 42, 0, 3))
        output = []
        for index in range(3):
            output += self.node.call(f'T {NOW+3+index} {4000+1000*index} 32')
        fragments = [bytes.fromhex(value)[6:] for kind, value in output if kind == 'D']
        self.assertEqual(b''.join(fragments), self.image)

    def test_busy_trial_can_move_its_report_route_without_starting_another_download(self):
        self.authorize(path=[255,1])
        for index in range(3):
            self.fragment(index)
        self.node.command(wire.INSTALL,struct.pack('<I',42)+self.sha,path=[255,1])
        body=struct.pack('<II',42,len(self.image))+self.sha+bytes.fromhex(DEPLOYMENT)+bytes((255,1))+struct.pack('<I',36000)
        response=self.node.response(self.node.command(wire.AUTHORIZE,body,path=[1]))
        self.assertEqual(response.body[0],wire.BUSY)
        report=self.node.response(self.node.call(f'T {NOW+1} 2000 32'))
        self.assertEqual(report.path,[1])
        self.assertEqual(report.body[9:11],bytes((4,5)))
        report_id,xfer=struct.unpack_from('<II',report.body,1)
        self.node.command(wire.REPORT_ACK,struct.pack('<II',report_id,xfer))
        self.node.call(f'T {NOW+2} 3000 32')
        self.assertEqual(self.authorize().body,b'\x00\x01\x01')

    def test_old_probe_cannot_replace_the_current_report_route(self):
        self.authorize(path=[255,1])
        self.node.command(wire.PROBE,path=[1])
        old=wire.encode(KEY,DEPLOYMENT,wire.PROBE,1,NOW+600,DEVICE,[255,1])
        self.assertEqual(self.node.command(wire.PROBE,raw=old),[])
        report=self.node.response(self.node.call(f'T {NOW+1} 2000 32'))
        self.assertEqual(report.path,[1])

    def test_control_persistence_failure_revokes_and_reports_an_active_lease(self):
        body=struct.pack('<IIB',9,NOW+3600,1)
        self.node.command(wire.PREPARE,body)
        self.node.command(wire.ACTIVATE,body)
        self.node.call('FAIL 1')
        response=self.node.response(self.node.command(wire.PROBE))
        self.assertEqual(response.body[0],wire.STORAGE_ERROR)
        loss=self.node.response(self.node.call(f'T {NOW+1} 2000 32'))
        self.assertEqual(loss.op,wire.ACTIVATE|128)
        self.assertEqual(loss.body,b'\x03')


if __name__ == '__main__':
    unittest.main()
