"""Comprueba la incorporación provisional aislada con tramas cifradas y SQLite."""
import base64
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from buffer import GatewayBuffer
from gateway_service import GatewayService
import identity
import node_replacement_radio as radio
try:
    from node_replacement_ticket import BootChallenge, Claims, Phase, sign
except ModuleNotFoundError as error:
    if error.name != 'node_replacement_ticket':
        raise
    from server.api.node_replacement_ticket import BootChallenge, Claims, Phase, sign
import protocol
import replacement_radio_exchange as exchange
from test_catalog_relay import catalog


class NodeReplacementRadioTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict('os.environ', {'MODULINKR_IDENTITY_CONFIG': str(directory / 'identity.json')}))
        self.now, self.monotonic = 100, 100.
        self.enterContext(patch('node_replacement_radio.time.time', side_effect=lambda: self.now))
        self.enterContext(patch('gateway_service.time.monotonic', side_effect=lambda: self.monotonic))
        self.service = GatewayService()
        self.service.buf = GatewayBuffer(str(directory / 'gateway.db'))
        self.addCleanup(self.service.buf.close)
        self.service.identity = identity.WireIdentity(self.service.buf.conn)
        self.service.net_id = 42
        self.service.sec_key = bytes(range(16))
        self.service._radio_profile = self.service._desired_radio_profile()
        self.service._radio_rx_ready = True
        self.service._rotate_replacement_radio_profile()
        self.service.ser = Mock()
        self.service.ser.write.side_effect = len
        self.service._gw_sec_ts = lambda: self.now
        self.conn = self.service.buf.conn
        self.root, self.old, self.new, self.relay = self.service.identity.uid, '112233445500', '112233445501', '112233445502'
        self.logical, self.relay_address = 7, 9
        self.boot, self.relay_boot, self.seq = 13, 16, 0
        self.scope = '223344556600'
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = self.key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        self.digest = hashlib.sha256(b'configuration').hexdigest()
        self.data = catalog(self.logical)
        self.tag = hashlib.sha256(self.data).digest()[:8]
        self.challenge = bytes(range(16))
        self.backup_revision = dict(node_id=self.logical, revision=2, device_uid=self.old, operation_id='b1' * 16,
                                    configuration_hash='c3' * 32, schema_version='3.8', credentials_complete=True,
                                    created_at='2026-12-03T10:00:00+00:00')
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            identity.observe(self.conn, self.logical, self.old, 12)
            identity.observe(self.conn, self.relay_address, self.relay, self.relay_boot)
            self.replacement = identity.reserve_node_replacement(self.conn, deployment_id=self.scope, origin=self.logical,
                                                                  previous_uid=self.old, uid=self.new, owner='lab')
            self.operation = self.replacement.operation_id
            identity.prepare_node_replacement(self.conn, self.operation, self.digest, self.backup_revision['revision'],
                                              self.old, 'node', revision_operation_id=self.backup_revision['operation_id'],
                                              revision_configuration_hash=self.backup_revision['configuration_hash'])
            self.permit = self.ticket(Phase.PERMIT)
            identity.store_node_replacement_permit(self.conn, self.replacement, self.boot, self.public, self.permit)

    def ticket(self, phase, request=None):
        evidence = None if request is None else BootChallenge(request.boot_id, request.catalog_tag, request.nonce)
        claims = Claims(phase, bytes.fromhex(self.scope), bytes.fromhex(self.root), self.logical,
                        bytes.fromhex(self.old), bytes.fromhex(self.new), bytes.fromhex(self.operation),
                        1, 90, 500, bytes.fromhex(self.digest), evidence)
        return sign(self.key, claims)

    def send(self, body, *, origin=0, hop=0, sender=None, boot=None, hop_uid=None, hop_boot=None, tag=None, key=True,
             kind=exchange.FRAME_NODE_REPLACEMENT):
        self.seq += 1
        sender = sender or self.new
        boot = boot or self.boot
        hop_uid, hop_boot = hop_uid or sender, hop_boot or boot
        raw = bytearray((0x40, self.service.net_id, hop, 255, origin, 255, self.seq, 0, kind, 3, len(body)))
        raw += bytes.fromhex(sender + self.root) + (tag or self.tag) + struct.pack('<I', boot)
        raw += bytes.fromhex(hop_uid) + struct.pack('<I', hop_boot) + self.seq.to_bytes(3, 'little')
        if key:
            stamp = struct.pack('<I', self.now)
            raw += stamp + protocol._aesccm(self.service.sec_key).encrypt(bytes(raw[35:48]), body, bytes(raw) + stamp)
        else:
            raw += body
        raw += struct.pack('<H', protocol.crc16_modbus(raw))
        self.service.handle_rx_line(f'[rx] #1 len={len(raw)} rssi=-61 snr=10 hex={raw.hex()}')

    def send_catalog(self, **route):
        fragments = [self.data[i:i + exchange.CATALOG_CHUNK] for i in
                     range(0, len(self.data), exchange.CATALOG_CHUNK)]
        for index in reversed(range(len(fragments))):
            header = exchange.CATALOG_HEADER.pack(1, exchange.CATALOG_PHASE, bytes.fromhex(self.operation),
                                                   index, len(fragments))
            self.send(header + fragments[index], **route)

    def transmit(self):
        self.service.ser.reset_mock()
        self.service._flush_node_replacement_radio()
        self.assertTrue(self.service.ser.write.called)
        command, tx, data = self.service.ser.write.call_args.args[0].decode().split()
        raw = bytes.fromhex(data)
        self.assertEqual(command, 'TX')
        self.service.handle_rx_line(f'[tx] id={tx} len={len(raw)} tx=0 rx=0 total=1')
        self.monotonic = self.service.radio_tx_available_at + .001
        return protocol.parse_frame(raw, self.service.sec_key)

    def holder(self):
        return self.conn.execute('SELECT uid,boot,conflict FROM identity_bindings WHERE origin=?',
                                 (self.logical,)).fetchone()

    def test_isolated_direct_catalog_and_signed_commit_remain_bound_to_attempt(self):
        self.send(self.permit + self.challenge, key=False)
        self.send_catalog()
        self.assertFalse(radio.pending_signatures(self.conn))
        self.send(self.permit + self.challenge)
        self.send_catalog(boot=self.boot + 1)
        self.assertFalse(radio.pending_signatures(self.conn))
        self.send_catalog()
        welcome, = radio.pending_signatures(self.conn)
        self.assertEqual((welcome.kind, welcome.boot_id, welcome.catalog_tag, welcome.nonce),
                         ('welcome', self.boot, self.tag, self.challenge))
        self.assertEqual(self.holder(), (self.old, 12, 0))
        self.assertIsNone(self.service.buf.catalog_get(self.logical))
        self.assertIsNone(radio.ready_for_usb(self.conn, self.operation))
        self.assertFalse(radio.complete_signature(self.conn, welcome, self.ticket(Phase.COMMIT, welcome)))
        self.assertTrue(radio.defer_signature(self.conn, welcome, 105))
        self.assertFalse(radio.pending_signatures(self.conn))
        self.now = 105
        with self.conn:
            self.assertTrue(radio.complete_signature(self.conn, welcome, self.ticket(Phase.WELCOME, welcome)))
        first = self.transmit()
        self.assertEqual((first['origin_id'], first['dest_id'], first['hop_dst'], first['payload'][1]),
                         (255, 0, 0, Phase.WELCOME))
        proof = radio.ready_for_usb(self.conn, self.operation)
        self.assertEqual(proof.configuration_hash, self.digest)
        self.assertEqual(proof.catalog['node_id'], self.logical)
        self.assertEqual(self.holder(), (self.old, 12, 0))
        committed = self.ticket(Phase.COMMIT, proof)
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            self.assertTrue(radio.store_commit(self.conn, self.operation, committed))
            self.assertIsNone(radio.committed_ticket(self.conn, self.operation))
            self.assertIsNone(radio.next_transmission(self.conn))
            identity.record_node_replacement_cutover(self.conn, self.replacement, 'fixture-intent')
            identity.set_verified_replacement_catalog(self.conn, self.replacement, proof.catalog)
            identity.activate_node_replacement(self.conn, self.replacement, 'fixture')
            identity.finish_node_replacement_cutover(self.conn, self.replacement, 'fixture-intent')
        second = self.transmit()
        self.assertEqual(second['payload'][1], Phase.COMMIT)
        self.assertEqual(self.holder(), (self.new, self.boot, 0))
        self.assertIsNone(radio.next_transmission(self.conn))
        self.now += radio.COMMIT_RESEND_DELAY
        self.assertEqual(self.transmit()['payload'][1], Phase.COMMIT)
        self.assertIsNone(radio.next_transmission(self.conn))
        self.now += 3
        self.send(self.permit + self.challenge)
        self.assertEqual(self.transmit()['payload'][1], Phase.COMMIT)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM identity_resolutions WHERE origin=?',
                                          (self.logical,)).fetchone(), (1,))
        self.now = 501
        self.assertEqual(radio.committed_ticket(self.conn, self.operation), committed)
        self.assertIsNone(radio.next_transmission(self.conn))

    def test_relay_requires_its_own_signed_admission_and_old_state_is_unchanged(self):
        route = {'hop': self.relay_address, 'hop_uid': self.relay, 'hop_boot': self.relay_boot}
        self.send(self.permit + self.challenge, **route)
        self.send_catalog(**route)
        self.assertFalse(radio.pending_signatures(self.conn))
        body = exchange.RELAY_CHALLENGE.pack(1, exchange.RELAY_CHALLENGE_PHASE, bytes.fromhex(self.operation),
                                            bytes(range(16, 32)))
        self.send(body, origin=self.relay_address, sender=self.relay, boot=self.relay_boot, **route)
        admission, = radio.pending_signatures(self.conn)
        self.assertEqual((admission.kind, admission.relay_device_uid, admission.boot_id),
                         ('relay_admission', self.relay, self.relay_boot))
        with self.conn:
            self.assertTrue(radio.complete_signature(self.conn, admission, self.ticket(Phase.RELAY_ADMISSION, admission)))
        first = self.transmit()
        self.assertEqual((first['dest_id'], first['dest_uid'], first['hop_dst'], first['payload'][1]),
                         (self.relay_address, self.relay, self.relay_address, Phase.RELAY_ADMISSION))
        self.send(self.permit + self.challenge, **route)
        self.send_catalog(**route)
        welcome, = radio.pending_signatures(self.conn)
        self.assertEqual(welcome.kind, 'welcome')
        with self.conn:
            self.assertTrue(radio.complete_signature(self.conn, welcome, self.ticket(Phase.WELCOME, welcome)))
        second = self.transmit()
        self.assertEqual((second['dest_id'], second['dest_uid'], second['hop_dst'], second['payload'][1]),
                         (0, '0' * 12, self.relay_address, Phase.WELCOME))
        self.assertEqual(self.holder(), (self.old, 12, 0))
        self.assertEqual(self.conn.execute('SELECT count(*) FROM node_status').fetchone(), (0,))
        self.assertEqual(self.conn.execute('SELECT count(*) FROM lora_return_routes').fetchone(), (0,))

    def test_open_radio_profile_still_requires_signed_permit_and_welcome(self):
        self.service.sec_key = None
        self.service._radio_profile = self.service._desired_radio_profile()
        tampered = self.permit[:-1] + bytes([self.permit[-1] ^ 1])
        self.send(tampered + self.challenge, key=False)
        self.send_catalog(key=False)
        self.assertFalse(radio.pending_signatures(self.conn))
        self.assertEqual(self.holder(), (self.old, 12, 0))
        self.send(self.permit + self.challenge, key=False)
        self.send_catalog(key=False)
        welcome, = radio.pending_signatures(self.conn)
        with self.conn:
            self.assertTrue(radio.complete_signature(self.conn, welcome, self.ticket(Phase.WELCOME, welcome)))
        self.assertEqual(self.transmit()['payload'][1], Phase.WELCOME)
        self.assertEqual(self.holder(), (self.old, 12, 0))

    def test_returning_to_the_original_profile_does_not_restore_the_previous_proof(self):
        self.send(self.permit + self.challenge)
        self.send_catalog()
        welcome, = radio.pending_signatures(self.conn)
        with self.conn:
            self.assertTrue(radio.complete_signature(self.conn, welcome, self.ticket(Phase.WELCOME, welcome)))
        self.assertIsNotNone(radio.ready_for_usb(self.conn, self.operation))
        original = self.service.radio_profile()
        self.service._apply_profile({**original, 'freq_hz': original['freq_hz'] + 100_000})
        self.service._apply_profile(original)
        self.service._radio_profile = self.service._desired_radio_profile()
        self.send(self.permit + self.challenge)
        self.send_catalog()
        self.assertIsNone(radio.ready_for_usb(self.conn, self.operation))
        self.assertIsNone(radio.next_transmission(self.conn))
        self.assertEqual(self.holder(), (self.old, 12, 0))

    def _resume_same_replacement(self, *, previously_applied):
        import node_backup_api as api
        import node_replacement_signing as signer

        config = json.dumps({
            'schema_version': '3.8',
            'node': {'id': self.logical, 'type': 'node', 'deployment_id': self.scope, 'device_uid': self.new},
            'transport': {'lora': {}, 'mesh': {}}, 'modbus': {},
        }, separators=(',', ':'))
        self.digest = hashlib.sha256(config.encode()).hexdigest()
        self.permit = self.ticket(Phase.PERMIT)
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            self.conn.execute('UPDATE identity_node_replacements SET config_hash=? WHERE operation_id=?',
                              (self.digest, self.operation))
            identity.store_node_replacement_permit(self.conn, self.replacement, self.boot, self.public, self.permit)
        self.send(self.permit + self.challenge)
        self.send_catalog()
        welcome, = radio.pending_signatures(self.conn)
        with self.conn:
            self.assertTrue(radio.complete_signature(self.conn, welcome, self.ticket(Phase.WELCOME, welcome)))
        self.assertEqual(self.transmit()['payload'][1], Phase.WELCOME)
        proof = radio.ready_for_usb(self.conn, self.operation)
        checkpoint = api._cutover_checkpoint((self.replacement, identity.node_replacement_preparation(
            self.conn, self.operation), (self.boot, self.public, self.permit), proof, self.root))
        original_ticket = self.ticket(Phase.COMMIT, proof)
        self.conn.execute('BEGIN IMMEDIATE')
        with self.conn:
            identity.record_node_replacement_cutover(self.conn, self.replacement, checkpoint)
            if previously_applied:
                self.assertTrue(radio.store_commit(self.conn, self.operation, original_ticket))
                identity.set_verified_replacement_catalog(self.conn, self.replacement, proof.catalog)
                identity.activate_node_replacement(self.conn, self.replacement, identity.REPLACEMENT_RESOLUTION)
                identity.finish_node_replacement_cutover(self.conn, self.replacement, checkpoint)

        self.now = 501
        renewed_boot = self.boot + 1
        fresh_nonce = b'fresh nonce 0001'
        self.assertEqual(len(fresh_nonce), 16)
        scope = ('node-replacement-tickets/operations/' + self.operation)
        permits, signatures = [], {}
        applied_response = dict(operation_id=self.operation, node_id=self.logical, device_uid=self.new,
                                configuration_hash=self.digest, generation=1, state='applied', is_current=True,
                                commit_digest=hashlib.sha256(original_ticket).hexdigest())

        def signed(phase, evidence=None):
            return sign(self.key, Claims(phase, bytes.fromhex(self.scope), bytes.fromhex(self.root), self.logical,
                bytes.fromhex(self.old), bytes.fromhex(self.new), bytes.fromhex(self.operation),
                1, 501, 900, bytes.fromhex(self.digest), evidence))

        permit = signed(Phase.PERMIT)

        def server(method, path, *, body=None, bearer=None, actor=None, params=None, timeout=None):
            if method == 'GET' and path.endswith('/revisions'):
                return {'revisions': [self.backup_revision]}
            if method == 'GET' and path == scope + '/applied':
                self.assertEqual(bearer, 'operator-bearer')
                return applied_response
            if path == scope + '/resume':
                self.assertEqual(body, {'device_uid': self.new, 'boot_id': renewed_boot,
                                        'configuration_hash': self.digest})
                self.assertEqual(bearer, 'operator-bearer')
                permits.append(permit)
                return {'ticket': base64.b64encode(permit).decode()}
            if path == scope + '/welcome':
                self.assertEqual(actor, self.replacement.owner)
                phase = Phase.WELCOME
            elif path == scope + '/commit':
                self.assertEqual(bearer, 'operator-bearer')
                phase = Phase.COMMIT
            else:
                raise AssertionError(path)
            challenge = BootChallenge(body['boot_id'], bytes.fromhex(body['catalog_tag']), bytes.fromhex(body['nonce']))
            self.assertEqual(challenge, BootChallenge(renewed_boot, self.tag, fresh_nonce))
            if phase not in signatures:
                signatures[phase] = signed(phase, challenge)
            return {'ticket': base64.b64encode(signatures[phase]).decode()}

        db_path = self.conn.execute('PRAGMA database_list').fetchone()[2]
        self.enterContext(patch.object(api.netstatus, 'DB_PATH', db_path))
        self.enterContext(patch.object(api.cloud_runtime, 'deployment_id', return_value=self.scope))
        self.enterContext(patch.object(api.cloud_runtime, 'request', side_effect=server))
        self.enterContext(patch.object(api.setup_state, 'runtime_write_access', side_effect=lambda **_: nullcontext(True)))
        outbox = self.enterContext(patch.object(api, 'sync_queue')).return_value.enqueue
        parameters = {'device_uid': self.new, 'boot_id': renewed_boot, 'configuration': config}
        arguments = self.logical, self.operation, parameters, 'operator-bearer', self.replacement.owner
        if not previously_applied:
            applied_response.update(state='prepared', is_current=False, commit_digest=None)
            with self.assertRaises(api.HTTPException) as unavailable:
                api.network_permit(*arguments)
            self.assertEqual(unavailable.exception.status_code, 409)
            self.assertIsNone(radio.resume_lease(self.conn, self.operation))
            applied_response.update(state='applied', is_current=True, commit_digest=hashlib.sha256(original_ticket).hexdigest())
        first = api.network_permit(*arguments)
        self.assertEqual(api.network_permit(*arguments), first)
        self.assertEqual(permits, [permit])
        self.assertEqual(radio.resume_lease(self.conn, self.operation).permit, permit)
        if not previously_applied:
            self.assertEqual(identity.node_replacement_cutover_intent(self.conn, self.logical), (self.operation, checkpoint))
        self.send(permit + self.challenge, boot=renewed_boot)
        self.send_catalog(boot=renewed_boot)
        self.assertFalse(radio.pending_signatures(self.conn))
        self.send(permit + fresh_nonce, boot=renewed_boot)
        self.send_catalog(boot=renewed_boot)
        self.assertEqual(signer.deliver_signatures(), 1)
        self.assertEqual(self.transmit()['payload'][1], Phase.WELCOME)
        parameters.update(catalog_tag=self.tag.hex(), nonce=fresh_nonce.hex())
        if not previously_applied:
            with patch.object(api, 'latest_replacement_revision',
                              return_value=self.backup_revision | {'operation_id': 'a2' * 16}):
                with self.assertRaises(api.HTTPException) as changed:
                    api.commit_network_replacement(*arguments)
                self.assertEqual(changed.exception.detail, 'node_configuration_revision_conflict')
            self.assertNotIn(Phase.COMMIT, signatures)
            outbox.assert_not_called()
            self.assertEqual(self.holder(), (self.old, 12, 0))
        result = api.commit_network_replacement(*arguments)
        self.assertEqual(api.commit_network_replacement(*arguments), result)
        self.assertEqual(base64.b64decode(result['ticket']), signatures[Phase.COMMIT])
        self.assertEqual(outbox.call_count, int(not previously_applied))
        self.assertEqual(self.holder(), (self.new, self.boot, 0))
        self.assertEqual(identity.node_replacement_preparation(self.conn, self.operation).candidate_catalog,
                         json.dumps(proof.catalog))
        self.assertEqual(self.conn.execute('SELECT count(*) FROM identity_resolutions').fetchone(), (1,))
        self.assertEqual(self.transmit()['payload'][1], Phase.COMMIT)
        with self.conn, self.assertRaisesRegex(ValueError, 'node_replacement_conflict'):
            self.conn.execute('BEGIN IMMEDIATE')
            identity.reserve_node_replacement(self.conn, deployment_id=self.scope, origin=self.logical,
                                              previous_uid=self.new, uid='112233445599', owner='lab')
        with self.conn:
            radio.rotate_profile(self.conn)
        self.assertIsNone(radio.ready_for_usb(self.conn, self.operation))
        with self.assertRaises(api.HTTPException) as rotated:
            api.network_permit(*arguments)
        self.assertEqual(rotated.exception.detail, 'node_replacement_resume_pending')

    def test_expired_remote_commit_is_recovered_before_local_activation(self):
        self._resume_same_replacement(previously_applied=False)

    def test_expired_delivery_is_recovered_without_second_local_activation(self):
        self._resume_same_replacement(previously_applied=True)
