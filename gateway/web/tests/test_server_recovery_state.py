"""Comprueba el acceso local de recuperación y su persistencia."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from server_recovery_state import (ATTEMPT_LIMIT, RETRY_WINDOW, SESSION_LIFETIME, RecoveryError,
                                   ServerRecoveryState)


class RecoveryStateTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name) / 'recovery'
        self.now = 20000
        self.state = self.new_state()

    def new_state(self):
        return ServerRecoveryState(self.directory, clock=lambda: self.now)

    def error(self, code, function, *args, **kwargs):
        with self.assertRaises(RecoveryError) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, 'server_recovery_' + code)
        return caught.exception

    def test_issue_only_returns_secret_at_issuance_and_stores_hash(self):
        self.assertFalse(self.state.configured())
        self.error('credential_required', self.state.unlock, 'incorrecto')
        self.error('session_required', self.state.session, None)
        secret = self.state.issue()
        self.assertTrue(self.new_state().configured())
        self.assertEqual(len(secret), 43)
        self.error('credential_exists', self.state.issue)
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.state.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(secret.encode(), self.state.path.read_bytes())
        with closing(sqlite3.connect(self.state.path)) as database:
            digest, key = database.execute('SELECT credential_hash, signing_key FROM server_recovery').fetchone()
        self.assertEqual(digest, sha256(secret.encode()).digest())
        self.assertEqual(len(key), 32)
        self.assertNotEqual(digest, key)

    def test_rate_limit_counts_malformed_requests_and_survives_restart(self):
        secret = self.state.issue()
        for attempt in range(ATTEMPT_LIMIT):
            self.error('credential_invalid', self.new_state().unlock, 'malformed' if attempt % 2 else 'A' * 43)
        self.now += 10
        error = self.error('rate_limited', self.new_state().unlock, secret)
        self.assertEqual(error.retry_after, RETRY_WINDOW - 10)
        self.now += RETRY_WINDOW - 10
        self.assertEqual(self.new_state().session(self.new_state().unlock(secret)), self.now + SESSION_LIFETIME)

    def test_ticket_tampering_expiry_and_restart(self):
        ticket = self.state.unlock(self.state.issue())
        issued = self.now
        self.now += SESSION_LIFETIME - 1
        self.assertEqual(self.new_state().session(ticket), issued + SESSION_LIFETIME)
        tampered = ticket[:-1] + ('1' if ticket.endswith('0') else '0')
        self.error('session_required', self.state.session, tampered)
        self.now += 1
        self.error('session_required', self.state.session, ticket)
        self.now -= 1
        self.error('session_required', self.new_state().session, ticket)

    def test_concurrent_unlocks_share_one_rate_limit(self):
        self.state.issue()

        def attempt(_):
            try:
                self.new_state().unlock('A' * 43)
            except RecoveryError as error:
                return error.code
            self.fail('Se aceptó una credencial incorrecta')

        with ThreadPoolExecutor(max_workers=8) as pool:
            counts = Counter(pool.map(attempt, range(2 * ATTEMPT_LIMIT)))
        self.assertEqual(counts, {'server_recovery_credential_invalid': ATTEMPT_LIMIT,
                                  'server_recovery_rate_limited': ATTEMPT_LIMIT})

    def test_rotate_and_revoke_invalidate_tickets(self):
        before = self.state.issue()
        old_ticket = self.state.unlock(before)
        after = self.new_state().issue(rotate=True)
        self.error('credential_invalid', self.state.unlock, before)
        self.error('session_required', self.state.session, old_ticket)
        first = self.state.unlock(after)
        second = self.state.unlock(after)
        self.error('session_required', self.state.session, first)
        self.state.revoke(second)
        self.error('session_required', self.new_state().session, second)
        self.assertEqual(self.state.session(self.state.unlock(after)), self.now + SESSION_LIFETIME)

    def test_continuation_owner_survives_expiry_but_changes_on_rotation(self):
        code = self.state.issue()
        expired = self.state.unlock(code)
        owner = self.state.continuation_owner(expired)
        self.assertNotEqual(owner, expired)
        self.now += SESSION_LIFETIME
        self.error('session_required', self.new_state().continuation_owner, expired)
        ticket = self.new_state().unlock(code)
        self.assertEqual(self.new_state().continuation_owner(ticket), owner)
        rotated = self.state.unlock(self.state.issue(rotate=True))
        self.error('session_required', self.state.continuation_owner, ticket)
        self.assertNotEqual(self.state.continuation_owner(rotated), owner)

    def test_symlink_and_broad_permissions_are_rejected(self):
        self.state.issue()
        self.state.path.chmod(0o644)
        self.error('storage_unavailable', self.new_state().configured)
        self.state.path.unlink()
        self.state.path.symlink_to('/dev/null')
        self.error('storage_unavailable', self.new_state().configured)

    def test_clock_rollback_fails_closed_across_processes(self):
        credential = self.state.issue()
        token = self.state.unlock(credential)
        self.now += 20
        self.state.session(token)
        self.now -= 10
        self.error('session_required', self.new_state().session, token)
        error = self.error('rate_limited', self.new_state().unlock, credential)
        self.assertEqual(error.retry_after, 10)


if __name__ == '__main__':
    unittest.main()
