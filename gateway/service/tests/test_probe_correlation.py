"""Correlación de sondeos simultáneos sin radio ni banco físico."""
import ast
from collections import deque
from pathlib import Path
import sqlite3
import struct
import sys
import types
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'gateway_service.py'
sys.path.insert(0, str(SOURCE.parent))
import protocol


def service_from_source(source):
    tree=ast.parse(source)
    methods=[node for item in tree.body if isinstance(item,ast.ClassDef) for node in item.body if isinstance(node,ast.FunctionDef) and node.name in ('probe_tick','probe_on_pong')]
    namespace={'sqlite3':sqlite3,'PROBE_TIMEOUT_S':6,'LOG':types.SimpleNamespace(info=lambda *_args:None),
               'protocol':types.SimpleNamespace(build_node_ping=lambda *args:args)}
    exec(compile(ast.Module(body=methods,type_ignores=[]),str(SOURCE),'exec'),namespace)
    pending=deque([dict(id=1,origin=7,para_que=1),dict(id=2,origin=23,para_que=1)])
    states=[]
    buffer=types.SimpleNamespace(expire_probes=lambda _:[],probe_next=lambda:pending.popleft() if pending else None,
                                 probe_state=lambda *args:states.append(args))
    service=types.SimpleNamespace(buf=buffer,_probe_chk=0,_probe_req=0,_probe_vivo=None,_pending_probes={},
                                  _config_hop=lambda origin:origin,_tx=lambda _, *, sent:None,_next_gw_seq=lambda:1,
                                  net_id=1,max_ttl=4,sec_key=None,_gw_sec_ts=lambda:0)
    for name in ('probe_tick','probe_on_pong'):
        setattr(service,name,types.MethodType(namespace[name],service))
    return service,states


class CorrelationTests(unittest.TestCase):
    def parse_pong(self, payload):
        packet = bytearray([protocol.IDENTITY_SCHEMA_VERSION, 1, 7, 255, 7, 255,
                            1, 0, protocol.FRAME_NODE_PONG, 4, len(payload)])
        node_uid, gateway_uid = bytes.fromhex('010203040507'), bytes.fromhex('0102030405ff')
        packet += node_uid + gateway_uid + bytes(8) + struct.pack('<I', 1)
        packet += node_uid + struct.pack('<I', 1) + b'\x01\x00\x00' + payload
        packet += struct.pack('<H', protocol.crc16_modbus(packet))
        return protocol.parse_frame(packet)

    def test_invalid_pong_does_not_produce_a_verdict(self):
        for payload in (b'\x01\x00\x00', b'\x01\x00\x00\x00\x00',
                        b'\x01\x00\x02\x00', b'\x01\x00\x00\x01',
                        b'\x01\x00\x01\x00', b'\x01\x00\x01\xff'):
            with self.subTest(payload=payload):
                result = self.parse_pong(payload)
                self.assertIn('error', result)
                self.assertNotIn('probe_ready', result)

    def test_valid_pong_keeps_request_id_ready_and_busy_reason(self):
        for verdict, reason in ((0, 0), (1, 1), (1, 2), (1, 3), (1, 4)):
            with self.subTest(verdict=verdict, reason=reason):
                result = self.parse_pong(struct.pack('<HBB', 972, verdict, reason))
                self.assertNotIn('error', result)
                self.assertEqual(result['probe_req'], 972)
                self.assertIs(result['probe_ready'], verdict == 0)
                self.assertEqual(result['probe_motivo'], reason)

    def test_two_outstanding_probes_accept_both_replies_in_either_order(self):
        for order in ((7,23),(23,7)):
            service,states=service_from_source(SOURCE.read_text())
            service.probe_tick(10);service.probe_tick(10.6)
            for origin in order:
                service.probe_on_pong(dict(origin_id=origin,probe_req=1 if origin==7 else 2,probe_ready=True))
            self.assertEqual({state[0] for state in states if state[1]=='done'},{1,2})

    def test_unknown_request_and_duplicate_reply_do_not_confirm_another_probe(self):
        service,states=service_from_source(SOURCE.read_text())
        service.probe_tick(10)
        service.probe_on_pong(dict(origin_id=23,probe_req=1,probe_ready=True))
        service.probe_on_pong(dict(origin_id=7,probe_req=2,probe_ready=True))
        self.assertFalse(any(state[1]=='done' for state in states))
        for _ in range(2):service.probe_on_pong(dict(origin_id=7,probe_req=1,probe_ready=True))
        self.assertEqual(sum(state[1]=='done' for state in states),1)

    def test_expired_probe_is_removed_without_growing_the_tracking_map(self):
        service,states=service_from_source(SOURCE.read_text())
        service.probe_tick(10);service.probe_tick(20)
        service.probe_on_pong(dict(origin_id=7,probe_req=1,probe_ready=True))
        self.assertFalse(any(state[1]=='done' and state[0]==1 for state in states))
        self.assertLessEqual(len(service._pending_probes),1)
