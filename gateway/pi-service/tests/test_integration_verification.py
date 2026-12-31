"""Comprueba la corrección de verificaciones externas ante lecturas contradictorias."""
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

GATEWAY = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(GATEWAY / 'pi-service'), str(GATEWAY / 'pi-web')]

from buffer import GatewayBuffer
import integration_commands as worker


class IntegrationVerificationTests(unittest.TestCase):
    def test_conflicting_sample_corrects_each_report_once_without_repeating_the_write(self):
        for route, prefix in ((worker.ROUTE, 'ext_'), (worker.MCP_ROUTE, 'mcp_')):
            with self.subTest(route=route):
                self.check_conflict(route, prefix)

    def check_conflict(self, route, prefix):
        directory = self.enterContext(TemporaryDirectory())
        path = Path(directory) / 'gateway.db'
        buffer = GatewayBuffer(str(path))
        self.addCleanup(buffer.close)
        db = buffer.conn
        db.row_factory = sqlite3.Row
        db.execute(worker.SCHEMA)
        db.execute("""INSERT INTO modbus_commands(id,origin,device_uid,device,action,value_json,body,
            state,created,expires,updated,verified_boot_id,verified_ts,verified_seq,verified_value_json)
            VALUES(1,1,'111111111111',1,'pump','1',X'00','confirmed',1,500,40,2,100,3,'1')""")
        command = 'a' * 32
        db.execute("""INSERT INTO integration_commands
            (deployment,command_id,client_id,point_key,request_id,expires,initial,reported)
            VALUES(?,?,?,?,1,500,'queued','confirmed')""", ('D', command, prefix + 'b' * 24, 'c' * 32))
        db.commit()
        with patch.object(worker.netstatus, 'DB_PATH', str(path)), \
                patch.object(worker.time, 'time', return_value=200), \
                patch.object(worker.cloud_runtime, 'request', side_effect=lambda *args, **kw: kw['body']) as send:
            worker.report('D', None, route)
            worker.report('D', None, route)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.kwargs['body']['state'], 'verified')
            key = (1, '111111111111', 2, 100, 3)
            self.assertFalse(buffer._sample_matches(key, b'first', None, b'second', dict(origin=1)))
            db.commit()
            worker.report('D', None, route)
            worker.report('D', None, route)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args.args, ('POST', route + command + '/result'))
            self.assertEqual(send.call_args.kwargs['body'], {'state': 'confirmed', 'verification_conflict': True})
            self.assertEqual(db.execute('SELECT reported FROM integration_commands').fetchone()[0], 'sample_conflict')
            commands = db.execute('SELECT id,state,verification_conflict FROM modbus_commands').fetchall()
            self.assertEqual([tuple(row) for row in commands], [(1, 'confirmed', 1)])
