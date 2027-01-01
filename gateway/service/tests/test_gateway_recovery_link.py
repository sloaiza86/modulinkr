from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from backup_radio_profile import DEFAULTS, LoRaProfile, radio_profile_commitment
from buffer import GatewayBuffer
import gateway_recovery_exchange as exchange
from gateway_recovery_link import (CHALLENGES, INVITE_INTERVAL, JOBS, RADIO_RECOVERY_KEYS_MEMBER, RADIO_RECOVERY_MEMBER,
                                   RESTORES, RadioRecovery, RestoreIntent, load_radio_recovery_backup)
import identity
import protocol
from server.api.gateway_recovery_ticket import RecoveryChallenge, seal, sign_invitation


DEPLOYMENT = '111213141516'
OLD = '010203040506'
NEW = '212223242526'
NODE = '313233343536'
RELAY = '414243444546'
OPERATION = '28' * 16
OLD_KEY = b'o' * 16
NETWORK = 42


def public(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


class GatewayRecoveryLinkTests(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory(prefix='modulinkr-recovery-link-')
        self.addCleanup(area.cleanup)
        path = str(Path(area.name) / 'gateway.db')
        self.buffer = GatewayBuffer(path)
        self.addCleanup(self.buffer.close)
        self.conn = self.buffer.conn
        self.now = 1800000000
        self.authority = ec.generate_private_key(ec.SECP256R1())
        self.recipient = ec.generate_private_key(ec.SECP256R1())
        with patch.object(identity, 'host_uid', return_value=NEW):
            self.context = identity.WireIdentity(self.conn)
        for origin, uid in ((2, NODE), (6, RELAY)):
            self.assertTrue(identity.observe(self.conn, origin, uid, 1))
        self.conn.commit()
        self.manager = RadioRecovery(path, clock=lambda: self.now)

    def invitation(self, operation=OPERATION, generation=1, previous=OLD):
        return sign_invitation(self.authority, deployment_uid=bytes.fromhex(DEPLOYMENT),
            previous_uid=bytes.fromhex(previous), replacement_uid=bytes.fromhex(NEW),
            operation_id=bytes.fromhex(operation), generation=generation,
            issued_at=self.now, expires_at=self.now + 600)

    def stage(self, invite=None, key=OLD_KEY):
        return self.manager.stage(invite or self.invitation(), public(self.authority), key,
                                  deployment=DEPLOYMENT, gateway=NEW)

    def challenge_frame(self, nonce, *, origin=2, hop=2, boot=4, uid=NODE, key=OLD_KEY, tx_uid=None):
        tx_uid = tx_uid or (uid if hop == origin else RELAY)
        body = exchange.CHALLENGE.pack(bytes.fromhex(OLD), 0, nonce)
        content = exchange.payload(exchange.Phase.CHALLENGE, OPERATION, body)
        header = bytearray((protocol.IDENTITY_SCHEMA_VERSION, NETWORK, hop, 255, origin, 255, 0, 0,
                           protocol.FRAME_GATEWAY_RECOVERY, 4, len(content)))
        header += bytes.fromhex(uid + NEW) + bytes(8) + struct.pack('<I', boot)
        header += bytes.fromhex(tx_uid) + struct.pack('<I', boot if hop == origin else 3) + b'\x05\x00\x00'
        header += struct.pack('<I', self.now)
        blob = header + protocol._aesccm(key).encrypt(bytes(header[35:48]), content, bytes(header))
        return bytes(blob) + struct.pack('<H', protocol.crc16_modbus(blob))

    def encode(self, transmission):
        return exchange.build_downlink(self.context, NETWORK, 1, 4, transmission.phase,
            transmission.operation, transmission.body, transmission.key, self.now, request=transmission.request)

    def assert_invitation_key(self, transmission, correct_key, other_key):
        self.assertEqual(transmission.phase, exchange.Phase.INVITATION)
        wire = self.encode(transmission)
        parsed = protocol.parse_frame(wire, correct_key)
        self.assertNotIn('error', parsed)
        self.assertEqual(parsed['payload'], exchange.payload(exchange.Phase.INVITATION, OPERATION, transmission.body))
        self.assertIn('error', protocol.parse_frame(wire, other_key))
        return wire[35:48]

    def backup_source(self, current_key, *, include_keys):
        area = self.enterContext(TemporaryDirectory(prefix='modulinkr-recovery-backup-'))
        stage = Path(area)
        (stage / 'gateway').mkdir(mode=0o700)
        members = self.manager.capture_backup(stage, deployment=DEPLOYMENT, gateway=NEW, current_key=current_key,
                                              include_keys=include_keys)
        return stage, members

    def clean_target(self, stage):
        database = stage / 'restored' / 'gateway.db'
        database.parent.mkdir(mode=0o700)
        buffer = GatewayBuffer(str(database))
        self.addCleanup(buffer.close)
        with patch.object(identity, 'host_uid', return_value=NEW):
            identity.WireIdentity(buffer.conn)
        return RadioRecovery(database, clock=lambda: self.now), buffer.conn

    def test_only_the_protected_copy_can_resume_a_historic_operation_on_a_clean_database(self):
        original_invitation = self.invitation()
        radio_key = self.stage(original_invitation)
        self.now += 601
        stage, members = self.backup_source(radio_key, include_keys=False)
        self.assertEqual(set(members), {RADIO_RECOVERY_MEMBER})
        self.assertFalse((stage / RADIO_RECOVERY_KEYS_MEMBER).exists())
        public_context = load_radio_recovery_backup(stage)
        self.assertEqual((public_context.invitation.operation, public_context.wire), (OPERATION, original_invitation))
        self.assertIsNone(public_context.previous_key)
        self.assertIsNone(public_context.radio_key)
        restored, conn = self.clean_target(stage)
        restored.restore_backup(public_context, deployment=DEPLOYMENT, gateway=NEW, current_key=radio_key)
        renewed = self.invitation()
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_profile_invalid'):
            restored.stage(renewed, public_context.authority, radio_key,
                           deployment=DEPLOYMENT, gateway=NEW, resume_only=True)
        self.assertEqual(restored.status(NEW), {'state': 'not_started'})
        self.assertTrue(restored.operational_key_ready(conn, NEW, radio_key))

    def test_encrypted_context_reseals_the_same_pair_and_waits_for_a_fresh_invitation(self):
        original_invitation = self.invitation()
        radio_key = self.stage(original_invitation)
        self.assertTrue(self.manager.receive(self.conn, self.challenge_frame(b'n' * 16), NETWORK, NEW, radio_key))
        self.assertEqual(len(self.manager.pending(NEW)), 1)
        self.now += 601
        stage, members = self.backup_source(radio_key, include_keys=True)
        self.assertEqual(set(members), {RADIO_RECOVERY_MEMBER, RADIO_RECOVERY_KEYS_MEMBER})
        self.assertTrue(all(path.stat().st_mode & 0o777 == 0o600 for path in members.values()))
        context = load_radio_recovery_backup(stage)
        self.assertEqual((context.previous_key, context.radio_key), (OLD_KEY, radio_key))
        self.assertNotIn(repr(radio_key), repr(context))
        restored, conn = self.clean_target(stage)

        with self.assertRaisesRegex(ValueError, 'gateway_recovery_backup_invalid'):
            restored.restore_backup(context, deployment=DEPLOYMENT, gateway=NEW, current_key=b'x' * 16)
        restored.restore_backup(context, deployment=DEPLOYMENT, gateway=NEW, current_key=radio_key)
        first = conn.execute(f'SELECT * FROM {JOBS}').fetchone()
        self.assertEqual(conn.execute(f'SELECT expires,next_invite,switched FROM {JOBS}').fetchone(), (0, 0, 1))
        self.assertEqual(conn.execute(f'SELECT count(*) FROM {CHALLENGES}').fetchone(), (0,))
        self.assertNotEqual(restored.key_path.read_bytes(), self.manager.key_path.read_bytes())
        self.assertEqual(restored.pending(NEW), [])
        self.assertIsNone(restored.next_transmission(conn, NEW, radio_key))
        self.assertTrue(restored.operational_key_ready(conn, NEW, radio_key))
        restored.restore_backup(context, deployment=DEPLOYMENT, gateway=NEW, current_key=radio_key)
        self.assertEqual(conn.execute(f'SELECT * FROM {JOBS}').fetchone(), first)

        with self.assertRaisesRegex(ValueError, 'gateway_recovery_invitation_invalid'):
            restored.stage(original_invitation, context.authority, radio_key,
                           deployment=DEPLOYMENT, gateway=NEW, resume_only=True)
        renewed = self.invitation()
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_profile_invalid'):
            restored.stage(renewed, context.authority, radio_key, deployment=DEPLOYMENT, gateway=NEW,
                           resume_only=True, committed_key_digest=sha256(b'x' * 16).digest())
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_profile_invalid'):
            restored.stage(self.invitation(previous=RELAY), context.authority, radio_key,
                           deployment=DEPLOYMENT, gateway=NEW, resume_only=True)
        self.assertEqual(restored.stage(renewed, context.authority, radio_key, deployment=DEPLOYMENT, gateway=NEW,
                                        resume_only=True, committed_key_digest=sha256(radio_key).digest()), radio_key)
        active = conn.execute(f'SELECT * FROM {JOBS}').fetchone()
        first_transmission = restored.next_transmission(conn, NEW, radio_key)
        self.assert_invitation_key(first_transmission, radio_key, OLD_KEY)
        restored.note_sent(conn, first_transmission)
        self.now += INVITE_INTERVAL
        self.assert_invitation_key(restored.next_transmission(conn, NEW, radio_key), OLD_KEY, radio_key)

        saved = conn.execute(f'SELECT * FROM {JOBS}').fetchone()
        self.assertNotEqual(active, saved)
        restored.restore_backup(context, deployment=DEPLOYMENT, gateway=NEW, current_key=radio_key)
        self.assertEqual(conn.execute(f'SELECT * FROM {JOBS}').fetchone(), saved)
        new_key = restored.stage(self.invitation(operation='e' * 32, generation=2), context.authority, radio_key,
                                 deployment=DEPLOYMENT, gateway=NEW)
        newer = conn.execute(f'SELECT * FROM {JOBS}').fetchone()
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_backup_invalid'):
            restored.restore_backup(context, deployment=DEPLOYMENT, gateway=NEW, current_key=radio_key)
        self.assertEqual(conn.execute(f'SELECT * FROM {JOBS}').fetchone(), newer)
        self.assertNotEqual(radio_key, new_key)

    def test_backup_rejects_malformed_members_and_an_unverified_invitation(self):
        radio_key = self.stage()
        stage, members = self.backup_source(radio_key, include_keys=True)
        metadata, keys = members[RADIO_RECOVERY_MEMBER], members[RADIO_RECOVERY_KEYS_MEMBER]
        content = metadata.read_bytes()
        entry = json.loads(content)
        original_signature = entry['invitation']
        entry['invitation'] = original_signature[:-2] + ('01' if original_signature.endswith('00') else '00')
        metadata.write_text(json.dumps(entry))
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_backup_invalid'):
            load_radio_recovery_backup(stage)
        metadata.write_bytes(b'{"version":1,' + content[1:])
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_backup_invalid'):
            load_radio_recovery_backup(stage)
        metadata.unlink()
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_backup_invalid'):
            load_radio_recovery_backup(stage)
        metadata.write_bytes(content)
        metadata.chmod(0o600)
        keys.unlink()
        keys.symlink_to(metadata)
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_backup_invalid'):
            load_radio_recovery_backup(stage)

    def test_restore_intent_persists_resume_only_and_reads_an_existing_table(self):
        self.conn.execute(f'''CREATE TABLE {RESTORES}(id INTEGER PRIMARY KEY, job_id TEXT, operation TEXT,
            deployment TEXT, gateway TEXT, previous_gateway TEXT, started INTEGER)''')
        scope = ('ae' * 16, OPERATION, DEPLOYMENT, NEW, OLD)
        self.conn.execute(f'INSERT INTO {RESTORES} VALUES(1,?,?,?,?,?,1)', scope)
        self.conn.commit()
        self.assertEqual(self.manager.restore_intent(), RestoreIntent(*scope, started=True))
        upgraded = RestoreIntent(*scope, started=True, resume_only=True)
        self.manager.remember_restore(upgraded)
        self.assertEqual(self.manager.restore_intent(), upgraded)
        committed = replace(upgraded, expected_generation=1, profile_sha256='e' * 64)
        self.manager.remember_restore(committed)
        resumed = replace(committed, started=False, job_id='af' * 16)
        self.manager.remember_restore(resumed)
        self.assertEqual(self.manager.restore_intent(), replace(resumed, started=True))
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_profile_invalid'):
            self.manager.remember_restore(replace(resumed, profile_sha256='f' * 64))
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_request_invalid'):
            self.manager.remember_restore(replace(resumed, expected_generation=None))
        self.assertEqual(self.manager.restore_intent(), replace(resumed, started=True))

    def test_protected_stage_checks_the_retained_previous_key_after_the_operating_key_changes(self):
        values = {**DEFAULTS, 'security_enabled': True, 'network_id': NETWORK}
        digest = radio_profile_commitment(LoRaProfile(values, OLD_KEY.hex()))

        def stage(key, profile):
            return self.manager.stage(self.invitation(), public(self.authority), key, deployment=DEPLOYMENT,
                                      gateway=NEW, radio_profile_values=profile,
                                      expected_previous_profile_sha256=digest)

        with self.assertRaisesRegex(ValueError, 'gateway_recovery_profile_invalid'):
            stage(b'z' * 16, values)
        new_key = stage(OLD_KEY, values)
        expires, = self.conn.execute(f'SELECT expires FROM {JOBS}').fetchone()
        self.now += 1
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_profile_invalid'):
            stage(new_key, {**values, 'network_id': NETWORK + 1})
        self.assertEqual(self.conn.execute(f'SELECT expires FROM {JOBS}').fetchone()[0], expires)
        self.assertEqual(stage(new_key, values), new_key)
        self.manager.remember_restore(RestoreIntent('ea' * 16, OPERATION, DEPLOYMENT, NEW, OLD,
                                                    expected_generation=2, profile_sha256=digest))
        self.assertFalse(self.manager.operational_key_ready(self.conn, NEW, new_key))

    def test_staged_radio_never_sends_recovery_with_the_old_operational_profile(self):
        new_key = self.stage()
        self.assertNotEqual(new_key, OLD_KEY)
        self.assertFalse(self.manager.operational_key_ready(self.conn, NEW, OLD_KEY))
        self.assertIsNone(self.manager.next_transmission(self.conn, NEW, OLD_KEY))
        self.assertFalse(self.manager.receive(self.conn, self.challenge_frame(b'n' * 16), NETWORK, NEW, OLD_KEY))
        self.assertTrue(self.manager.operational_key_ready(self.conn, NEW, new_key))
        invite = self.manager.next_transmission(self.conn, NEW, new_key)
        self.assertEqual(invite.phase, exchange.Phase.INVITATION)
        wire = self.encode(invite)
        old_context = protocol.parse_frame(wire, OLD_KEY)
        self.assertNotIn('error', old_context)
        self.assertEqual((old_context['dest_id'], old_context['hop_dst'], old_context['device_uid']), (0, 0, NEW))
        self.assertIn('error', protocol.parse_frame(wire, new_key))
        self.manager.note_sent(self.conn, invite)
        self.assertIsNone(self.manager.next_transmission(self.conn, NEW, new_key))
        persisted = self.conn.execute('SELECT keys FROM gateway_recovery_radio_jobs').fetchone()[0]
        self.assertNotIn(OLD_KEY, persisted)
        self.assertNotIn(new_key, persisted)

    def test_restored_gateway_waits_for_current_operation_without_announcing_with_previous_key(self):
        intent = RestoreIntent('ae' * 16, OPERATION, DEPLOYMENT, NEW, OLD)
        self.manager.remember_restore(intent)
        self.assertFalse(self.manager.operational_key_ready(self.conn, NEW, OLD_KEY))
        self.assertTrue(self.manager.operational_key_ready(self.conn, OLD, OLD_KEY))
        new_key = self.stage()
        self.assertFalse(self.manager.operational_key_ready(self.conn, NEW, OLD_KEY))
        self.assertTrue(self.manager.operational_key_ready(self.conn, NEW, new_key))
        self.assertFalse(self.manager.operational_key_ready(self.conn, NEW, OLD_KEY))
        self.manager.mark_restore_started(intent)
        self.assertTrue(self.manager.operational_key_ready(self.conn, NEW, new_key))

    def test_relay_challenge_schedules_issued_pair_and_keeps_same_node_identity(self):
        new_key = self.stage()
        profile = {**DEFAULTS, 'security_enabled': True, 'network_id': NETWORK}

        def confirmed(deployment=DEPLOYMENT, gateway=NEW, key=new_key, *, values=profile):
            return self.manager.confirmed_operational_profile(deployment, gateway, key, profile_values=values)

        self.assertFalse(confirmed())
        self.assertTrue(self.manager.operational_key_ready(self.conn, NEW, new_key))
        self.now += 600
        self.assertEqual(self.stage(self.invitation(), key=new_key), new_key)
        self.manager.note_sent(self.conn, self.manager.next_transmission(self.conn, NEW, new_key))
        nonce = b'n' * 16
        self.assertFalse(self.manager.receive(
            self.conn, self.challenge_frame(nonce, hop=6, tx_uid=NODE), NETWORK, NEW, new_key))
        self.assertFalse(self.manager.receive(
            self.conn, self.challenge_frame(nonce, hop=6, key=new_key), NETWORK, NEW, new_key))
        self.assertTrue(self.manager.receive(self.conn, self.challenge_frame(nonce, hop=6), NETWORK, NEW, new_key))
        request, = self.manager.pending(NEW)
        self.assertEqual((request.challenge.device_uid, request.challenge.hop_uid), (NODE, RELAY))
        ticket, envelope = seal(self.authority, public(self.recipient), RecoveryChallenge(
            bytes.fromhex(DEPLOYMENT), 2, bytes.fromhex(NODE), bytes.fromhex(OLD), bytes.fromhex(NEW),
            bytes.fromhex(OPERATION), 0, 4, nonce), 1, new_key)
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_transition_invalid'):
            self.manager.accept_signature(request, ticket, envelope[:-1] + bytes([envelope[-1] ^ 1]))
        self.assertTrue(self.manager.accept_signature(request, ticket, envelope))
        self.assertEqual(self.manager.pending(NEW), [])
        first = self.manager.next_transmission(self.conn, NEW, new_key)
        self.assertEqual((first.phase, first.body), (exchange.Phase.TICKET, ticket))
        wire = self.encode(first)
        self.assertEqual(len(wire), 242)
        parsed = protocol.parse_frame(wire, OLD_KEY)
        self.assertEqual((parsed['hop_dst'], parsed['dest_id'], parsed['dest_uid']), (6, 2, NODE))
        self.assertIn('error', protocol.parse_frame(wire, new_key))
        self.manager.note_sent(self.conn, first)
        self.now += 3
        second = self.manager.next_transmission(self.conn, NEW, new_key)
        self.assertEqual((second.phase, second.body), (exchange.Phase.ENVELOPE, envelope))
        wire = self.encode(second)
        self.assertNotIn('error', protocol.parse_frame(wire, OLD_KEY))
        self.assertIn('error', protocol.parse_frame(wire, new_key))
        self.manager.note_sent(self.conn, second)
        self.assertFalse(self.manager.status(NEW)['observed'])
        self.assertIsNone(self.manager.sample_receipt(self.conn, NEW, 2, NODE, 5, self.now, 17, OLD_KEY))
        self.assertFalse(self.manager.status(NEW)['observed'])
        self.assertIsNone(self.manager.sample_receipt(self.conn, NEW, 2, NODE, 4, self.now, 17, new_key))
        self.assertEqual(self.manager.pending_observations(NEW), [])
        receipt = self.manager.sample_receipt(self.conn, NEW, 2, NODE, 5, self.now, 17, new_key)
        self.assertTrue(self.manager.store_sample_receipt(self.conn, receipt, NEW, new_key))
        self.assertEqual(self.manager.status(NEW)['observed'], 1)
        self.assertEqual(self.manager.status(NEW)['confirmed'], 0)
        self.assertFalse(confirmed())
        observation, = self.manager.pending_observations(NEW)
        sample = dict(node_id=2, device_uid=NODE, boot_id=5, ts=self.now, seq=17)
        self.assertEqual(vars(observation), {'operation_id': OPERATION, **sample})
        self.assertEqual(self.manager.confirm_observations(NEW, OPERATION, [dict(sample, seq=18)]), 0)
        self.manager.defer_observations(NEW, OPERATION, [sample])
        self.assertEqual(self.manager.pending_observations(NEW), [])
        self.now += 600
        self.assertEqual(self.manager.pending_observations(NEW), [observation])
        self.assertEqual(self.manager.confirm_observations(NEW, OPERATION, [sample]), 1)
        self.assertEqual(self.manager.status(NEW)['confirmed'], 1)
        self.assertTrue(confirmed())
        for deployment, gateway, key in ((OLD, NEW, new_key), (DEPLOYMENT, OLD, new_key), (DEPLOYMENT, NEW, OLD_KEY)):
            self.assertFalse(confirmed(deployment, gateway, key))
        self.assertEqual(self.manager.confirm_observations(NEW, OPERATION, [sample]), 0)
        self.assertEqual(self.conn.execute('SELECT uid FROM identity_bindings WHERE origin=2').fetchone(), (NODE,))

        profile_digest = radio_profile_commitment(LoRaProfile(profile, OLD_KEY.hex()))
        intent = RestoreIntent('ae' * 16, OPERATION, DEPLOYMENT, NEW, OLD,
                               expected_generation=1, profile_sha256=profile_digest)
        self.manager.remember_restore(intent)
        self.assertFalse(confirmed())
        self.manager.mark_restore_started(intent)
        self.assertTrue(confirmed())
        self.assertFalse(confirmed(values={**profile, 'network_id': NETWORK + 1}))
        for other_intent in (replace(intent, operation_id='ff' * 16), replace(intent, previous_gateway=RELAY),
                             replace(intent, deployment=RELAY), replace(intent, gateway=RELAY)):
            self.manager.remember_restore(replace(other_intent, started=True))
            self.assertFalse(confirmed())
        self.manager.remember_restore(replace(intent, started=True, expected_generation=2))
        self.assertFalse(confirmed())

        self.conn.execute(f'DELETE FROM {RESTORES}')
        self.conn.commit()
        next_key = self.stage(self.invitation(operation='ff' * 16, generation=2), key=new_key)
        self.assertTrue(self.manager.operational_key_ready(self.conn, NEW, next_key))
        self.assertFalse(confirmed(key=next_key))

    def test_deferred_sample_keeps_its_operation_challenge_and_original_time(self):
        from gateway_service import GatewayService

        key = self.stage()
        self.assertTrue(self.manager.operational_key_ready(self.conn, NEW, key))
        self.assertTrue(self.manager.receive(self.conn, self.challenge_frame(b'n'*16), NETWORK, NEW, key))
        with self.conn:
            self.conn.execute(f'UPDATE {CHALLENGES} SET dispatched=1')
        service = GatewayService()
        service.identity, service.buf = self.context, self.buffer
        service.gateway_recovery, service.sec_key = self.manager, key
        self.conn.execute('PRAGMA busy_timeout=25')
        writer = sqlite3.connect(self.buffer.db_path)
        self.addCleanup(writer.close)
        received = self.now
        receipt = self.manager.sample_receipt(self.conn, NEW, 2, NODE, 5, self.now, 17, key)
        self.assertIsNotNone(receipt)
        self.assertNotIn(key, vars(receipt).values())
        self.assertFalse(self.manager.store_sample_receipt(self.conn, receipt, NEW, OLD_KEY))
        self.assertFalse(self.manager.store_sample_receipt(self.conn, receipt, OLD, key))
        for table, assignment, value in ((JOBS, 'operation', '29'*16), (JOBS, 'generation', 2),
                                         (CHALLENGES, 'nonce', b'x'*16), (CHALLENGES, 'confirmed', 1)):
            with self.subTest(field=assignment):
                current = self.conn.execute(f'SELECT {assignment} FROM {table}').fetchone()[0]
                with self.conn:
                    self.conn.execute(f'UPDATE {table} SET {assignment}=?', (value,))
                self.assertFalse(self.manager.store_sample_receipt(self.conn, receipt, NEW, key))
                with self.conn:
                    self.conn.execute(f'UPDATE {table} SET {assignment}=?', (current,))
        writer.execute('BEGIN IMMEDIATE')
        service._save_radio_event('recovery_sample_2',
            lambda: self.manager.store_sample_receipt(self.conn, receipt, NEW, service.sec_key))
        self.assertIn('recovery_sample_2', service._radio_writes)
        writer.commit()
        self.now += 20
        time.sleep(0.06)
        service._retry_radio_event('recovery_sample_2')
        self.assertFalse(service._radio_writes)
        self.assertEqual(self.conn.execute(f'SELECT observed_at,observed_seq FROM {CHALLENGES}').fetchall(),
                         [(received, 17)])
        self.assertFalse(self.manager.store_sample_receipt(self.conn, receipt, NEW, key))

    def test_confirmed_operational_profile_does_not_create_a_database(self):
        path = self.manager.database.parent / 'missing.db'
        self.assertFalse(RadioRecovery(path).confirmed_operational_profile(DEPLOYMENT, NEW, OLD_KEY, profile_values=DEFAULTS))
        self.assertFalse(path.exists())

    def test_operation_renewal_requires_original_operation_and_reuses_key(self):
        new_key = self.stage()
        self.now += 600
        self.assertIsNone(self.manager.next_transmission(self.conn, NEW, new_key))
        self.assertEqual(self.stage(self.invitation(), key=new_key), new_key)
        another = 'ab' * 16
        with self.assertRaisesRegex(ValueError, 'gateway_recovery_profile_invalid'):
            self.stage(self.invitation(operation=another), key=new_key)
        self.assertEqual(self.manager.status(NEW)['operation_id'], OPERATION)

    def test_renewed_invitations_alternate_keys_at_the_same_total_rate_across_restart(self):
        issued = self.now
        first_window = self.invitation()
        new_key = self.stage(first_window)
        nonces = set()
        for _ in range(2):
            initial = self.manager.next_transmission(self.conn, NEW, new_key)
            nonces.add(self.assert_invitation_key(initial, OLD_KEY, new_key))
            self.manager.note_sent(self.conn, initial)
            self.now += INVITE_INTERVAL

        self.now = issued + 600
        self.assertIsNone(self.manager.next_transmission(self.conn, NEW, new_key))
        renewed = self.invitation()
        self.assertEqual(self.stage(renewed, key=new_key), new_key)
        first = self.manager.next_transmission(self.conn, NEW, new_key)
        self.assertEqual(first.body, renewed)
        nonces.add(self.assert_invitation_key(first, new_key, OLD_KEY))
        self.manager.note_sent(self.conn, first)

        self.assertEqual(self.stage(self.invitation(), key=new_key), new_key)
        self.manager = RadioRecovery(self.manager.database, clock=lambda: self.now)
        with patch.object(identity, 'host_uid', return_value=NEW):
            self.context = identity.WireIdentity(self.conn)
        for correct_key, alternate_key in ((OLD_KEY, new_key), (new_key, OLD_KEY)):
            self.now += INVITE_INTERVAL - 1
            self.assertIsNone(self.manager.next_transmission(self.conn, NEW, new_key))
            self.now += 1
            item = self.manager.next_transmission(self.conn, NEW, new_key)
            self.assertEqual(item.body, renewed)
            nonces.add(self.assert_invitation_key(item, correct_key, alternate_key))
            self.manager.note_sent(self.conn, item)
        self.assertEqual(len(nonces), 5)

    def test_receipt_from_previous_invitation_preserves_cadence_without_advancing_renewed_turn(self):
        initial = self.invitation()
        new_key = self.stage(initial)
        in_flight = self.manager.next_transmission(self.conn, NEW, new_key)
        self.assertEqual(in_flight.key, OLD_KEY)
        self.now += 1
        renewed = self.invitation()
        self.assertEqual(self.stage(renewed, key=new_key), new_key)
        self.manager.note_sent(self.conn, in_flight)
        self.now += INVITE_INTERVAL - 1
        self.manager.note_sent(self.conn, in_flight)
        self.assertIsNone(self.manager.next_transmission(self.conn, NEW, new_key))
        self.now += 1
        following = self.manager.next_transmission(self.conn, NEW, new_key)
        self.assertEqual(following.body, renewed)
        self.assert_invitation_key(following, new_key, OLD_KEY)

    def test_existing_job_without_invitation_turn_keeps_previous_key_until_renewal(self):
        new_key = self.stage()
        with self.conn:
            self.conn.execute(f'ALTER TABLE {JOBS} DROP COLUMN invite_transport')
        first = self.manager.next_transmission(self.conn, NEW, new_key)
        self.assert_invitation_key(first, OLD_KEY, new_key)
        self.manager.note_sent(self.conn, first)
        self.now += 600
        self.assertEqual(self.stage(self.invitation(), key=new_key), new_key)
        renewed = self.manager.next_transmission(self.conn, NEW, new_key)
        self.assert_invitation_key(renewed, new_key, OLD_KEY)
