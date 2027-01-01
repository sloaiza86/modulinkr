"""Comprueba los sobres LoRa y celulares de una copia remota íntegra."""

import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from buffer import GatewayBuffer
from gateway_service import GatewayService
import identity
import mesh_config
from node_remote_backup import (KEY_TABLE, RECOVERY_TABLE, REQUEST_SECONDS, RemoteBackupError,
                                RemoteNodeBackups, Target, WORK_TABLE)
import protocol


DEPLOYMENT = '010203040506'
DEVICE = '112233445566'
GATEWAY = '223344556677'
PUBLISHER = '334455667788'
OPERATION = '13' * 16
ORIGIN = 1
SECRET = 'ab' * 16


def mac(key, payload):
    return hmac.digest(key, payload, 'sha256')


class RemoteConfigBackupTransportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = str(Path(directory.name) / 'gateway.db')
        self.buf = GatewayBuffer(path)
        self.addCleanup(self.buf.close)
        self.gateway = GatewayService()
        self.gateway.buf = self.buf
        self.messages = []
        self.gateway.mqtt = SimpleNamespace(connected=True, deployment=DEPLOYMENT, publish_command=self.publish)
        self.enterContext(patch('mqtt_identity_service.api_configuration', return_value=SimpleNamespace(deployment_id=DEPLOYMENT)))
        self.gateway._tx = Mock(return_value=True)
        self.wall = int(time.time())
        self.manager = RemoteNodeBackups(path, clock=lambda: self.wall)
        self.gateway.remote_backups = self.manager
        for origin, uid in ((ORIGIN, DEVICE), (3, PUBLISHER), (255, GATEWAY)):
            self.assertTrue(identity.observe(self.buf.conn, origin, uid, 1))
        self.buf.conn.commit()
        self.target = Target(DEPLOYMENT, GATEWAY, ORIGIN, DEVICE)
        transport = {'lora': {}, 'mesh': {}}
        self.public_config = {'schema_version': '3.8', 'node': {'id': ORIGIN, 'deployment_id': DEPLOYMENT, 'type': 'node'},
                              'transport': transport, 'modbus': {}}
        effective = transport | {'lora': {'security': {'enabled': True, 'key': SECRET}}}
        self.full_config = self.public_config | {'transport': effective, 'notes': 'x' * 300}
        self.document = json.dumps(self.full_config, separators=(',', ':')).encode()
        self.digest = hashlib.sha256(self.document).digest()

    def publish(self, origin, message):
        self.messages.append((origin, json.loads(message)))
        return True

    def queue(self, transport, *, with_key=True):
        c = self.buf.conn
        with c:
            c.execute('BEGIN IMMEDIATE')
            route, publisher = ('[3,1]', 3) if transport == 'nbiot' else (None, None)
            push = c.execute('''INSERT INTO config_push(origin,config,created_ts,state,transport,route_json,publisher)
                VALUES(?,?,?,'pending',?,?,?)''',
                (ORIGIN, json.dumps(self.public_config), self.wall, transport, route, publisher)).lastrowid
            self.manager.register_push(push, self.target, OPERATION, conn=c)
            if with_key:
                self.key = self.manager.usb_key(self.target, conn=c)
                self.manager.confirm_usb_key(self.target, hashlib.sha256(self.key).digest(), conn=c)
        return push

    def radio_payload(self, expected_frame):
        call = self.gateway._tx.call_args
        frame = call.args[0]
        self.assertEqual(call.kwargs, {'expected_destination_uid': DEVICE})
        self.assertEqual(frame[protocol.OFF_FRAME_TYPE], expected_frame)
        return frame[protocol.OFF_PAYLOAD:protocol.OFF_PAYLOAD + frame[protocol.OFF_PAYLOAD_LEN]]

    def checked_commit(self, payload, *, keyed):
        self.assertEqual(len(payload), 90 if keyed else 58)
        self.assertEqual(payload[42:58], bytes.fromhex(OPERATION))
        if keyed:
            auth = mac(self.key, b'modulinkr-config-backup-auth-v1')
            self.assertEqual(payload[58:], mac(auth, b'modulinkr-config-backup-commit-v1' + self.target.wire() + payload[:58]))
        self.assertEqual(self.buf.conn.execute(f'SELECT commit_hash FROM {WORK_TABLE}').fetchone()[0],
                         hashlib.sha256(payload[:42]).digest())

    def checked_query(self, query, action, mask=0, operation_id=OPERATION):
        authority = self.anchor if action == 3 else b''
        self.assertEqual(len(query), 73 + len(authority))
        request, present, operation, challenge, kind = struct.unpack_from('<II16s16sB', query)
        self.assertEqual((present, operation, kind), (mask, bytes.fromhex(operation_id), action))
        scope = self.target.wire() + operation + challenge + query[:4]
        auth = mac(self.key, b'modulinkr-config-backup-auth-v1')
        self.assertEqual(query[41:-32], authority)
        self.assertEqual(query[-32:], mac(auth, b'modulinkr-config-backup-query-v1' + scope + query[4:8]
                                         + bytes([action]) + authority))
        return request, challenge, scope

    def response(self, scope, *, action, state, document=b'', boot=2, digest=None):
        nonce = bytes([action]) * 12
        authority = self.anchor if action == 3 else b''
        label = b'modulinkr-config-backup-response-v1' + scope + bytes([action]) + authority
        key = mac(self.key, b'modulinkr-config-backup-seal-v1')
        digest = self.digest if digest is None else digest
        return nonce + AESGCM(key).encrypt(nonce, struct.pack('<BI32s', state, boot, digest) + document, label)

    def fragments(self, data, limit):
        chunks = [data[i:i + limit] for i in range(0, len(data), limit)]
        return [(index, len(chunks), index * limit, chunk) for index, chunk in enumerate(chunks)]

    def deliver_lora(self, request, fragment, *, uid=DEVICE):
        index, total, offset, chunk = fragment
        self.gateway.config_on_data(dict(origin_id=ORIGIN, device_uid=uid, cfg_req=request,
            cfg_idx=index, cfg_total=total, cfg_offset=offset, cfg_chunk=chunk))

    def deliver_cellular(self, request, fragment, *, publisher=3):
        index, total, offset, chunk = fragment
        mesh_config.receive(self.gateway, publisher, dict(device_uid=DEVICE, publisher_uid=PUBLISHER,
            origin=ORIGIN, frame_type=protocol.FRAME_CONFIG_DATA,
            body=(struct.pack('<IBBH', request, index, total, offset) + chunk).hex()))

    def deliver_under_lock(self, deliver, request, fragment):
        writer = sqlite3.connect(self.buf.db_path)
        self.addCleanup(writer.close)
        writer.execute('BEGIN IMMEDIATE')
        sent = self.gateway._tx.call_count, len(self.messages)
        name = f'backup_response_{ORIGIN}_{request}'
        deliver(request, fragment)
        self.assertIn(name, self.gateway._radio_writes)
        self.assertFalse(self.buf.conn.in_transaction)
        self.assertTrue(writer.in_transaction)
        self.assertNotEqual(self.manager.status(self.target, OPERATION)['state'], 'ack_pending')
        writer.rollback()
        time.sleep(0.06)
        self.gateway._retry_radio_event(name)
        self.assertNotIn(name, self.gateway._radio_writes)
        self.assertEqual((self.gateway._tx.call_count, len(self.messages)), sent)
        self.assertFalse(self.buf.conn.in_transaction)

    def assert_private_capture(self):
        c = self.buf.conn
        self.assertEqual(c.execute('SELECT count(*) FROM config_read').fetchone(), (0,))
        self.assertEqual(c.execute('SELECT operation_id FROM node_config_outbox').fetchall(), [(OPERATION,)])
        self.assertNotIn(SECRET, '\n'.join(c.iterdump()))

    def prepare_recovery_routes(self):
        conn = self.buf.conn
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            self.key = self.manager.usb_key(self.target, conn=conn)
            self.manager.confirm_usb_key(self.target, hashlib.sha256(self.key).digest(), conn=conn)
        self.assertTrue(self.manager.needs_recovery_authority(DEPLOYMENT, GATEWAY))
        self.assertEqual(self.manager.recovery_targets(DEPLOYMENT, GATEWAY, conn=conn), ())
        self.anchor = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.manager.install_recovery_authority(DEPLOYMENT, GATEWAY, self.anchor)
        self.assertFalse(self.manager.needs_recovery_authority(DEPLOYMENT, GATEWAY))
        self.buf.learn_lora_return_route(dict(identity_verified=True, origin_id=ORIGIN, hop_src=ORIGIN,
            hop_dst=255, dest_id=255, device_uid=DEVICE, boot_id=1, tx_uid=DEVICE, tx_boot=1,
            tx_counter=1, path=[ORIGIN, 255]), self.wall)
        self.buf.observe_route(ORIGIN, self.wall, 1, 'nbiot', 3, [ORIGIN, 3], self.wall, self.wall)

    def test_gateway_collects_recovery_key_over_lora_and_publishes_once_after_restart(self):
        self.prepare_recovery_routes()
        self.gateway.config_read_tick(1)
        self.gateway.config_read_tick(2)
        operation = self.gateway.cfg_rx['backup'][1]
        request, _, scope = self.checked_query(self.radio_payload(protocol.FRAME_CONFIG_GET), 3,
                                               operation_id=operation)
        key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        response = self.response(scope, action=3, state=6, document=key, boot=1,
                                 digest=hashlib.sha256(key).digest())
        self.assertEqual(len(response), 130)
        self.deliver_lora(request, self.fragments(response, 176)[0])
        self.assertEqual(self.buf.conn.execute(f'SELECT boot_id,public_key,delivered FROM {RECOVERY_TABLE}').fetchone(),
                         (1, key, 0))

        restarted = RemoteNodeBackups(self.manager.db_path, clock=lambda: self.wall)
        sent = Mock(return_value={'state': 'enrolled'})
        with self.assertRaisesRegex(RemoteBackupError, 'node_gateway_recovery_receipt_invalid'):
            restarted.deliver_recovery(DEPLOYMENT, sent)
        self.assertFalse(restarted.deliver_recovery(DEPLOYMENT, sent))
        self.wall += REQUEST_SECONDS + 1
        reply = Mock(side_effect=lambda record: {'state': 'enrolled', **record})
        self.assertTrue(restarted.deliver_recovery(DEPLOYMENT, reply))
        self.assertFalse(restarted.deliver_recovery(DEPLOYMENT, reply))
        reply.assert_called_once_with(dict(node_id=ORIGIN, device_uid=DEVICE, boot_id=1, public_key=key.hex()))
        self.assertEqual(self.buf.conn.execute(f'SELECT delivered FROM {RECOVERY_TABLE}').fetchone(), (1,))
        self.assertEqual(self.buf.conn.execute('SELECT count(*) FROM config_read').fetchone(), (0,))
        other_anchor = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        with self.assertRaisesRegex(RemoteBackupError, 'node_gateway_recovery_authority_changed'):
            self.manager.install_recovery_authority(DEPLOYMENT, GATEWAY, other_anchor)

    def test_recovery_key_from_stale_boot_is_retried_over_cellular_route(self):
        self.prepare_recovery_routes()
        self.gateway.config_read_tick(1)
        self.gateway.config_read_tick(2)
        operation = self.gateway.cfg_rx['backup'][1]
        request, _, scope = self.checked_query(self.radio_payload(protocol.FRAME_CONFIG_GET), 3,
                                               operation_id=operation)
        key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        digest = hashlib.sha256(key).digest()
        stale = self.response(scope, action=3, state=6, document=key, boot=2, digest=digest)
        self.deliver_lora(request, self.fragments(stale, 176)[0])
        self.assertEqual(self.buf.conn.execute(f'SELECT public_key FROM {RECOVERY_TABLE}').fetchone(), (None,))
        self.wall += 31
        self.gateway.config_read_tick(35)
        self.assertIsNone(self.gateway.cfg_rx)
        mesh_config.tick(self.gateway, self.wall)
        publisher, message = self.messages[-1]
        self.assertEqual((publisher, message['path']), (3, [3, ORIGIN]))
        new_request, _, new_scope = self.checked_query(bytes.fromhex(message['body']), 3, operation_id=operation)
        self.assertNotEqual(new_scope, scope)
        response = self.response(new_scope, action=3, state=6, document=key, boot=1, digest=digest)
        self.deliver_cellular(new_request, self.fragments(response, 144)[0])
        self.assertEqual(self.buf.conn.execute(f'SELECT public_key FROM {RECOVERY_TABLE}').fetchone(), (key,))

    def test_unavailable_individual_key_defers_preparation_without_creating_a_radio_request(self):
        self.prepare_recovery_routes()
        with self.buf.conn as conn:
            conn.execute(f'UPDATE {KEY_TABLE} SET encrypted=? WHERE node_id=?', (bytes(44), ORIGIN))
        self.gateway.config_read_tick(1)
        self.assertIsNone(self.gateway.cfg_rx)
        self.assertEqual(self.manager.recovery_targets(DEPLOYMENT, GATEWAY, conn=self.buf.conn), ())
        self.assertEqual(self.buf.conn.execute(f'SELECT request_id,public_key FROM {RECOVERY_TABLE}').fetchone(),
                         (None, None))

    def test_busy_radio_preparation_resumes_without_repeating_the_send(self):
        from sqlite_contention import DatabaseTurns

        self.queue('lora')
        service = self.gateway
        service.config_tick(1)
        transfer = service.cfg_tx['xfer']
        service.cfg_tx['pending'].clear()
        writer = sqlite3.connect(self.buf.db_path)
        self.addCleanup(writer.close)
        turns = DatabaseTurns(self.buf.conn)

        def contend(operation, now):
            writer.execute('BEGIN IMMEDIATE')
            before = service._tx.call_count
            started = time.monotonic()
            self.assertFalse(turns.run('radio_controls', operation, now))
            self.assertLess(time.monotonic() - started, 0.5)
            self.assertEqual(service._tx.call_count, before)
            writer.commit()
            time.sleep(0.06)
            self.assertTrue(turns.run('radio_controls', operation, now + 0.1))
            self.assertEqual(service._tx.call_count, before + 1)

        contend(service.config_tick, 2)
        self.checked_commit(self.radio_payload(protocol.FRAME_CONFIG_COMMIT), keyed=True)
        service.config_on_result(dict(origin_id=ORIGIN, cfg_xfer=transfer, cfg_status=0,
                                      cfg_status_name='aplicado', cfg_detail=''))
        service.config_read_tick(3)
        contend(service.config_read_tick, 4)
        self.checked_query(self.radio_payload(protocol.FRAME_CONFIG_GET), 1)

    def test_lora_keeps_the_challenge_for_fragment_retry_and_acknowledges_after_storage(self):
        self.gateway.mqtt.connected = False
        self.gateway.mqtt.deployment = GATEWAY
        self.queue('lora')
        self.gateway.config_tick(1)
        transfer = self.gateway.cfg_tx['xfer']
        self.gateway.cfg_tx['pending'].clear()
        self.gateway.config_tick(2)
        self.checked_commit(self.radio_payload(protocol.FRAME_CONFIG_COMMIT), keyed=True)
        self.gateway.config_on_result(dict(origin_id=ORIGIN, cfg_xfer=transfer, cfg_status=0,
            cfg_status_name='aplicado', cfg_detail=''))
        self.gateway.config_read_tick(3)
        self.gateway.config_read_tick(4)
        request, challenge, scope = self.checked_query(self.radio_payload(protocol.FRAME_CONFIG_GET), 1)
        sealed = self.response(scope, action=1, state=2, document=self.document)
        fragments = self.fragments(sealed, 176)
        self.deliver_lora(request, fragments[-1], uid=PUBLISHER)
        self.assertEqual(self.gateway.cfg_rx['frags'], {})
        with patch('gateway_service.time.monotonic', return_value=15):
            self.deliver_lora(request, fragments[-1])
        self.wall += 20
        sent = self.gateway.cfg_rx['tries']
        self.gateway.config_read_tick(24)
        self.assertEqual(self.gateway.cfg_rx['tries'], sent)
        self.wall += 11
        self.gateway.config_read_tick(35)
        retry = self.checked_query(self.radio_payload(protocol.FRAME_CONFIG_GET), 1, 1 << (len(fragments) - 1))
        self.assertEqual(retry, (request, challenge, scope))
        for fragment in reversed(fragments[1:-1]):
            self.deliver_lora(request, fragment)
        self.deliver_under_lock(self.deliver_lora, request, fragments[0])
        self.assert_private_capture()
        self.assertEqual(self.manager.status(self.target, OPERATION)['state'], 'ack_pending')
        self.gateway.config_read_tick(36)
        self.gateway.config_read_tick(37)
        ack, _, ack_scope = self.checked_query(self.radio_payload(protocol.FRAME_CONFIG_GET), 2)
        self.assertNotEqual(ack, request)
        self.deliver_lora(ack, self.fragments(self.response(ack_scope, action=2, state=5), 176)[0])
        self.assertEqual(self.manager.status(self.target, OPERATION)['state'], 'delivered')

    def test_cellular_uses_same_commit_and_get_with_the_saved_route_without_public_readback(self):
        self.queue('nbiot')
        now = self.wall
        mesh_config.tick(self.gateway, now)
        data = bytes.fromhex(self.messages[-1][1]['body'])
        transfer = struct.unpack_from('<I', data)[0]
        total = data[5]
        mesh_config.receive(self.gateway, 3, dict(device_uid=DEVICE, publisher_uid=PUBLISHER,
            origin=ORIGIN, frame_type=protocol.FRAME_CONFIG_ACK,
            body=struct.pack('<IBI', transfer, total, (1 << total) - 1).hex()))
        mesh_config.tick(self.gateway, now + 1)
        self.checked_commit(bytes.fromhex(self.messages[-1][1]['body']), keyed=True)
        mesh_config.receive(self.gateway, 3, dict(device_uid=DEVICE, publisher_uid=PUBLISHER,
            origin=ORIGIN, frame_type=protocol.FRAME_CONFIG_RESULT, body=struct.pack('<IB', transfer, 0).hex()))
        mesh_config.tick(self.gateway, now + 2)
        publisher, message = self.messages[-1]
        self.assertEqual((publisher, message['path'], message['frame_type']), (3, [3, 1], protocol.FRAME_CONFIG_GET))
        request, _, scope = self.checked_query(bytes.fromhex(message['body']), 1)
        sealed = self.response(scope, action=1, state=2, document=self.document)
        fragments = self.fragments(sealed, 144)
        self.deliver_cellular(request, fragments[-1], publisher=4)
        self.assertEqual(next(iter(self.gateway._cellular_config.values()))['frags'], {})
        for fragment in reversed(fragments[1:]):
            self.deliver_cellular(request, fragment)
        self.deliver_under_lock(self.deliver_cellular, request, fragments[0])
        self.assert_private_capture()
        self.assertEqual(self.manager.status(self.target, OPERATION)['state'], 'ack_pending')

    def test_lora_recovers_confirmed_configuration_after_gateway_restart(self):
        push = self.queue('lora')
        self.gateway.config_tick(1)
        self.gateway.cfg_tx['pending'].clear()
        self.gateway.config_tick(2)
        self.checked_commit(self.radio_payload(protocol.FRAME_CONFIG_COMMIT), keyed=True)
        self.assertEqual(self.buf.conn.execute('SELECT state FROM config_push WHERE id=?', (push,)).fetchone(),
                         ('committing',))

        self.gateway.cfg_tx = None
        self.manager = RemoteNodeBackups(self.manager.db_path, clock=lambda: self.wall)
        self.gateway.remote_backups = self.manager
        self.gateway.config_read_tick(3)
        self.gateway.config_read_tick(4)
        request, _, scope = self.checked_query(self.radio_payload(protocol.FRAME_CONFIG_GET), 1)
        for fragment in self.fragments(self.response(scope, action=1, state=2, document=self.document), 176):
            self.deliver_lora(request, fragment)

        self.assert_private_capture()
        self.assertEqual(self.manager.status(self.target, OPERATION)['state'], 'ack_pending')
        self.assertEqual(self.buf.conn.execute('SELECT state,detail FROM config_push WHERE id=?', (push,)).fetchone(),
                         ('done', None))

    def test_cellular_confirmed_backup_resolves_an_expired_configuration_send(self):
        push = self.queue('nbiot')
        mesh_config.tick(self.gateway, self.wall)
        first_frame = bytes.fromhex(self.messages[-1][1]['body'])
        transfer = struct.unpack_from('<I', first_frame)[0]
        total = first_frame[5]
        mesh_config.receive(self.gateway, 3, dict(device_uid=DEVICE, publisher_uid=PUBLISHER,
            origin=ORIGIN, frame_type=protocol.FRAME_CONFIG_ACK,
            body=struct.pack('<IBI', transfer, total, (1 << total) - 1).hex()))
        mesh_config.tick(self.gateway, self.wall + 1)
        self.checked_commit(bytes.fromhex(self.messages[-1][1]['body']), keyed=True)
        self.gateway._cellular_config.clear()
        self.wall += mesh_config.TIMEOUT_S + 1
        mesh_config.tick(self.gateway, self.wall)
        self.assertEqual(self.buf.conn.execute('SELECT state FROM config_push WHERE id=?', (push,)).fetchone(),
                         ('failed',))

        message = self.messages[-1][1]
        self.assertEqual(message['frame_type'], protocol.FRAME_CONFIG_GET)
        request, _, scope = self.checked_query(bytes.fromhex(message['body']), 1)
        for fragment in self.fragments(self.response(scope, action=1, state=2, document=self.document), 144):
            self.deliver_cellular(request, fragment)

        self.assert_private_capture()
        self.assertEqual(self.buf.conn.execute('SELECT state,detail FROM config_push WHERE id=?', (push,)).fetchone(),
                         ('done', None))

    def test_no_individual_key_sends_usb_receipt_without_scheduling_a_read(self):
        self.queue('lora', with_key=False)
        self.gateway.config_tick(1)
        transfer = self.gateway.cfg_tx['xfer']
        self.gateway.cfg_tx['pending'].clear()
        self.gateway.config_tick(2)
        self.checked_commit(self.radio_payload(protocol.FRAME_CONFIG_COMMIT), keyed=False)
        self.gateway.config_on_result(dict(origin_id=ORIGIN, cfg_xfer=transfer, cfg_status=0,
            cfg_status_name='aplicado', cfg_detail=''))
        self.gateway.config_read_tick(3)
        self.assertIsNone(self.gateway.cfg_rx)
        self.assertEqual(self.manager.status(self.target, OPERATION)['state'], 'usb_required')
