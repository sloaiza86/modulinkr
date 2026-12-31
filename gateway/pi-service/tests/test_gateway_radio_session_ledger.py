"""Comprueba la continuidad de las sesiones de radio en una base local."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backup_snapshot import DATABASE_MEMBER, capture_gateway
from buffer import GatewayBuffer
import gateway_radio_sessions
from gateway_radio_sessions import RadioSessionLedger, RadioSessionUnavailable
import identity
import protocol


UID = '010203040506'
DEPLOYMENT = '010203040507'


def reservation(request, first, last):
    return dict(device_uid=UID, deployment_id=DEPLOYMENT, installation_id=request['installation_id'],
                request_id=request['request_id'], first_boot=first, last_boot=last)


class GatewayRadioSessionsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.database = self.root / 'buffer.db'
        self.ledger = RadioSessionLedger(self.database)
        self.enterContext(patch.object(identity, 'host_uid', return_value=UID))

    def test_running_gateway_rotates_into_reserved_wire_session_and_persists_identity(self):
        with closing(sqlite3.connect(self.database)) as connection:
            wire = identity.WireIdentity(connection)
            self.assertEqual(wire.nonce(), (1, 1))
            request = self.ledger.prepare_request(UID)
            self.assertEqual(request['minimum_boot'], 1)
            self.assertEqual(RadioSessionLedger(self.database).prepare_request(UID), request)
            self.ledger.accept_reservation(reservation(request, 50, 60))
            self.assertIsNone(self.ledger.prepare_request(UID))
            self.assertTrue(self.ledger.has_reservation(UID))
            self.assertFalse(self.ledger.session_in_reservation(UID, 1))
            secret = bytes(range(16))
            raw = protocol.identity_frame(protocol.build_beacon(1, 1, 4, 2000, secret, 2000), wire, secret)
            frame = protocol.parse_frame(raw, secret)
            self.assertEqual((frame['boot_id'], frame['tx_boot'], frame['tx_counter']), (50, 50, 1))
            self.assertEqual(connection.execute('SELECT boot FROM identity_bindings WHERE origin=255').fetchone(), (50,))
            self.assertTrue(wire.refresh_reservation())
            self.assertEqual(wire.nonce(), (50, 2))
            wire.counter = 0xFFFFFF
            self.assertEqual(wire.nonce(), (51, 1))

    def test_restarts_between_request_and_acceptance_require_a_new_request_with_updated_floor(self):
        with closing(sqlite3.connect(self.database)) as connection:
            original = identity.WireIdentity(connection)
            request = self.ledger.prepare_request(UID)
            restarted = identity.WireIdentity(connection)
            with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_session_boot_advanced'):
                self.ledger.accept_reservation(reservation(request, restarted.boot, restarted.boot + 5))
            self.assertFalse(self.ledger.has_reservation(UID))
            self.assertEqual(restarted.nonce(), (2, 1))
            with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_session_superseded'):
                original.nonce()
            retry = self.ledger.prepare_request(UID)
            self.assertNotEqual(retry['request_id'], request['request_id'])
            self.assertEqual(retry['minimum_boot'], restarted.boot)
            self.ledger.accept_reservation(reservation(retry, 20, 100))
            self.assertEqual(restarted.nonce(), (20, 1))

    def test_restore_discards_the_prior_block_and_reuses_the_request_before_and_after_grant(self):
        self.ledger.claim(UID)
        initial = self.ledger.prepare_request(UID)
        self.ledger.accept_reservation(reservation(initial, 10, 30))
        with closing(sqlite3.connect(self.database)) as connection:
            wire = identity.WireIdentity(connection)
            self.assertEqual(wire.nonce(), (10, 1))
            operation = 'a' * 32
            request = self.ledger.prepare_request(UID, restore=True, restoration_id=operation)
            self.assertNotEqual(request['installation_id'], initial['installation_id'])
            self.assertEqual(request['minimum_boot'], 30)
            self.assertFalse(self.ledger.has_reservation(UID))
            self.assertFalse(self.ledger.session_in_reservation(UID, 10))
            with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_sessions_unavailable'):
                wire.nonce()
            with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_sessions_unavailable'):
                identity.WireIdentity(connection)
            self.assertEqual(RadioSessionLedger(self.database).prepare_request(UID, restore=True, restoration_id=operation), request)
            with self.assertRaisesRegex(ValueError, 'gateway_radio_session_scope_changed'):
                self.ledger.accept_reservation(reservation(initial, 10, 30))
            self.ledger.accept_reservation(reservation(request, 31, 33))
            self.assertEqual(wire.nonce(), (31, 1))
            normal = self.ledger.prepare_request(UID)
            self.assertNotEqual(normal['request_id'], request['request_id'])
            self.assertEqual(self.ledger.prepare_request(UID, restore=True, restoration_id=operation), request)
            self.ledger.accept_reservation(reservation(request, 31, 33))
            newer = self.ledger.prepare_request(UID, restore=True, restoration_id='b' * 32)
            self.assertNotEqual(newer['installation_id'], request['installation_id'])
            self.assertEqual(newer['minimum_boot'], 33)

    def test_prefetch_preserves_unspent_sessions_and_offline_exhaustion_cannot_use_legacy(self):
        self.ledger.claim(UID)
        first = self.ledger.prepare_request(UID)
        self.ledger.accept_reservation(reservation(first, 5, 6))
        self.assertEqual(self.ledger.claim(UID).boot, 5)
        upcoming = self.ledger.prepare_request(UID)
        self.assertEqual(upcoming['minimum_boot'], 6)
        self.assertEqual(upcoming, RadioSessionLedger(self.database).prepare_request(UID))
        self.ledger.accept_reservation(reservation(upcoming, 50, 51))
        restarted = RadioSessionLedger(self.database)
        self.assertEqual([restarted.claim(UID).boot for _ in range(3)], [6, 50, 51])
        with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_sessions_unavailable'):
            restarted.claim(UID)
        self.assertTrue(restarted.has_reservation(UID))
        self.assertEqual(restarted.prepare_request(UID)['minimum_boot'], 51)

    def test_concurrent_connections_serialize_requests_and_claims(self):
        self.ledger.claim(UID)
        with ThreadPoolExecutor(max_workers=8) as workers:
            requests = list(workers.map(lambda _: RadioSessionLedger(self.database).prepare_request(UID), range(20)))
            self.assertEqual(requests, [requests[0]] * len(requests))
            reply = reservation(requests[0], 51, 100)
            list(workers.map(lambda _: RadioSessionLedger(self.database).accept_reservation(reply), range(8)))
            claims = list(workers.map(lambda _: RadioSessionLedger(self.database).claim(UID).boot, range(16)))
        self.assertEqual(sorted(claims), list(range(51, 67)))

    def test_crash_after_allocation_and_failed_identity_observation_do_not_reuse_boot(self):
        self.ledger.claim(UID)
        request = self.ledger.prepare_request(UID)
        self.ledger.accept_reservation(reservation(request, 80, 90))
        child = ('import os,sys; sys.path.insert(0,sys.argv[1]); from gateway_radio_sessions import RadioSessionLedger; '
                 'assert RadioSessionLedger(sys.argv[2]).claim(sys.argv[3]).boot == 80; os._exit(0)')
        source = str(Path(gateway_radio_sessions.__file__).resolve().parent)
        subprocess.run([sys.executable, '-B', '-c', child, source, str(self.database), UID], check=True)
        with closing(sqlite3.connect(self.database)) as connection:
            wire = identity.WireIdentity(connection)
            self.assertEqual(wire.nonce(), (81, 1))
            wire.counter = 0xFFFFFF
            with patch.object(identity, 'observe', side_effect=sqlite3.OperationalError('interrupted')):
                with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_session_identity_unavailable'):
                    wire.nonce()
            self.assertEqual(wire.nonce(), (82, 1))

    def test_removing_local_sqlite_cannot_restore_legacy_after_adoption(self):
        self.ledger.claim(UID)
        request = self.ledger.prepare_request(UID)
        self.ledger.accept_reservation(reservation(request, 100, 120))
        self.ledger.path.unlink()
        with closing(sqlite3.connect(self.database)) as connection:
            with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_sessions_unavailable'):
                identity.WireIdentity(connection)
        replacement = self.ledger.prepare_request(UID)
        self.assertNotEqual(replacement['installation_id'], request['installation_id'])
        self.ledger.accept_reservation(reservation(replacement, 121, 150))
        self.assertEqual(self.ledger.claim(UID).boot, 121)

    def test_restore_on_clean_storage_never_claims_before_receiving_the_server_reservation(self):
        self.assertIsNone(self.ledger.prepare_request(UID))
        restore = self.ledger.prepare_request(UID, restore=True)
        self.assertEqual(restore['minimum_boot'], 1)
        self.assertEqual(restore, self.ledger.prepare_request(UID, restore=True))
        with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_sessions_unavailable'):
            self.ledger.claim(UID)
        for invalid in ({'first_boot': 0}, {'first_boot': True}, {'request_id': 'f' * 32}, {'installation_id': 'e' * 32}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.ledger.accept_reservation(reservation(restore, 1000, 1004) | invalid)
        self.ledger.accept_reservation(reservation(restore, 1000, 1004))
        self.assertEqual(self.ledger.claim(UID).boot, 1000)
        self.assertEqual(self.ledger.prepare_request(UID, restore=True), restore)

    def test_marker_blocks_transmission_even_when_reservation_commit_was_interrupted(self):
        self.ledger.claim(UID)
        request = self.ledger.prepare_request(UID)
        write_marker = self.ledger._require_reservation

        def interrupted(uid):
            write_marker(uid)
            raise RuntimeError('interrupted')

        with patch.object(self.ledger, '_require_reservation', side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                self.ledger.accept_reservation(reservation(request, 50, 60))
        restarted = RadioSessionLedger(self.database)
        self.assertFalse(restarted.has_reservation(UID))
        with self.assertRaisesRegex(RadioSessionUnavailable, 'gateway_radio_sessions_unavailable'):
            restarted.claim(UID)
        self.assertEqual(restarted.prepare_request(UID), request)
        restarted.accept_reservation(reservation(request, 50, 60))
        self.assertEqual(restarted.claim(UID).boot, 50)

    def test_gateway_backup_does_not_export_the_local_counter_or_reservation(self):
        stage = self.root / 'archive'
        stage.mkdir()
        with closing(GatewayBuffer(str(self.database))) as gateway:
            wire = identity.WireIdentity(gateway.conn)
            request = self.ledger.prepare_request(UID)
            self.ledger.accept_reservation(reservation(request, 50, 60))
            self.assertEqual(wire.nonce(), (50, 1))
            files = capture_gateway(stage, database=self.database, preferences=self.root / 'preferences.json')
        self.assertTrue(self.ledger.path.exists())
        self.assertTrue(self.ledger._marker(UID).exists())
        self.assertFalse(any(path.name.startswith('.modulinkr-radio-') for path in stage.rglob('*')))
        with closing(sqlite3.connect(files[DATABASE_MEMBER])) as snapshot:
            self.assertEqual(snapshot.execute('SELECT origin FROM identity_bindings WHERE origin=255').fetchall(), [])
            self.assertEqual(snapshot.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'radio_%' OR name='sessions'").fetchall(), [])


if __name__ == '__main__':
    unittest.main()
