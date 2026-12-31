"""Limpieza del asistente con identidades y datos de prueba."""
from contextlib import closing
import os
import sqlite3
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'pi-service')]

import assistant_api as ai
from assistant_identity import principal
from assistant_sessions import SessionError
import lirki_api
from lirki_cleanup import purge_account
import lirki_reports as reports
from lirki_store import Conversations
from supervision import Notifications

ISSUER = 'https://one.example.test'
OTHER = 'https://two.example.test'
USER = 'opaque-id'
TARGET = principal(ISSUER, USER)
POINT = {'key': 'sample', 'label': {'origin': 7}}


class AccountCleanupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'private'
        self.enterContext(patch.dict(os.environ, MODULINKR_AI_SESSION_DB=str(self.root / 'sessions.db')))
        self.enterContext(patch.object(ai, '_store', None))
        self.enterContext(patch.object(ai, 'provider', ai.Provider()))
        self.notices = Notifications(self.root / 'notices.json')
        system = SimpleNamespace(supervisor=SimpleNamespace(store=self.notices))
        self.enterContext(patch.dict(sys.modules, systemapi=system))

    def access(self, issuer=ISSUER, subject=USER, sid='browser'):
        self.root.mkdir(exist_ok=True)
        return ai.AssistantAccess(subject, sid, issuer)

    def populate(self, store, access):
        actor = access.actor
        sid = ai.sessions().create(actor, 'meter', b'sample manual', 'draft', 'equipment')['id']
        turn = {'question': 'sample', 'answer': {'_signature': 'sample', '_workflow': {'created': time.time()}}}
        chat = store.append(actor, 2, access.owner[1], None, 0, turn, target={'action': 'sample'})['id']
        reports.schedule(store, actor, POINT, 'daily', 'UTC', 12)
        with store.transaction() as db:
            db.execute("INSERT INTO report_runs SELECT id,due,'{}' FROM schedules WHERE actor=?", (actor,))
        return sid, chat

    def test_only_exact_principal_including_all_sessions_and_dependents(self):
        store = Conversations(lirki_api.chat_path())
        ai.provider.state.update({'provider': 'openai', 'model': 'shared'}, 'fixture')
        shared = ai.provider.state.snapshot()
        target, peer, other = self.access(), self.access(subject='peer'), self.access(OTHER)
        second = self.access(sid='second')
        ids = {x.actor: self.populate(store, x) for x in (target, peer, other)}
        for _ in range(2):
            self.assertIsNone(purge_account(ISSUER, USER))
            self.assertTrue(target.closed and second.closed)
            self.assertEqual(ai.provider.state.snapshot(), shared)
            self.assertFalse(store.history(TARGET, 2))
            self.assertFalse(reports.summaries(store, TARGET))
            with self.assertRaises(SessionError):
                ai.sessions().catalog_manual(ids[TARGET][0], TARGET)
            with store.transaction(write=False) as db:
                self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
                for table in ('turns', 'proposals', 'drafts', 'report_runs'):
                    self.assertEqual(db.execute('SELECT count(*) FROM ' + table).fetchone()[0], 2)
            for x in (peer, other):
                sid, chat = ids[x.actor]
                self.assertFalse(x.closed)
                self.assertEqual(ai.sessions().catalog_manual(sid, x.actor), b'sample manual')
                self.assertEqual(store.read(x.actor, 2, chat)['turns'][0]['question'], 'sample')
                self.assertEqual(reports.summaries(store, x.actor)[0]['runs'], [{}])

    def test_missing_stores_and_keys_stay_absent(self):
        for args in [('', USER), (ISSUER, None), (' ', USER)]:
            with self.assertRaises(ValueError):
                purge_account(*args)
        purge_account(ISSUER, USER)
        self.assertFalse(self.root.exists())
        self.assertIsNone(ai._store)

    def test_retry_after_partial_failure(self):
        store = Conversations(lirki_api.chat_path())
        target = self.access()
        self.populate(store, target)
        with store.transaction() as db:
            db.execute("CREATE TRIGGER blocked BEFORE DELETE ON schedules BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            purge_account(ISSUER, USER)
        self.assertTrue(store.history(TARGET, 2))
        with store.transaction() as db:
            db.execute('DROP TRIGGER blocked')
        purge_account(ISSUER, USER)
        self.assertFalse(store.history(TARGET, 2))
        self.assertFalse(reports.summaries(store, TARGET))

    def test_only_personal_notifications_and_receipts_after_retry(self):
        peer = principal(ISSUER, 'peer')
        other = principal(OTHER, USER)
        for actor in (TARGET, peer, other):
            event = self.notices.event('private', 'Test', 'Test', 'info', '', time.time())
            event.update(recipient=actor, receipts={})
        self.notices.data['events'][1]['receipts'] = {TARGET: 'read', peer: 'read'}
        self.notices.event('system', 'service', 'test', 'info', '', time.time())
        self.notices.save(time.time())
        with patch('supervision.os.replace', side_effect=OSError), self.assertRaises(OSError):
            purge_account(ISSUER, USER)
        self.assertEqual(len(self.notices.data['events']), 4)
        purge_account(ISSUER, USER)
        saved = Notifications(self.notices.path).data
        self.assertTrue(saved['meta']['inbox_revision'])
        events = saved['events']
        self.assertEqual([e.get('recipient') for e in events], [peer, other, None])
        self.assertEqual(events[0]['receipts'], {peer: 'read'})

    def test_unattributed_chat_defers_cleanup_until_origin_is_proven(self):
        import assistant_identity

        path = lirki_api.chat_path()
        store = Conversations(path)
        old = assistant_identity.digest(USER)
        store.append(old, 1, b'fixture', None, 0, {'question': 'test', 'answer': {}})
        with store.transaction() as db:
            db.execute('PRAGMA user_version=0')
        with patch.object(assistant_identity, 'original_prefix', return_value=None):
            store = Conversations(path)
            with self.assertRaises(SessionError):
                purge_account(ISSUER, USER)
            self.assertTrue(store.history(old, 1))
        with patch.object(assistant_identity, 'original_prefix', return_value=assistant_identity.issuer_prefix(OTHER)):
            store = Conversations(path)
        purge_account(ISSUER, USER)
        self.assertTrue(store.history(principal(OTHER, USER), 1))

    def test_cold_store_preserves_unrelated_active_session(self):
        sessions = ai.sessions()
        other = principal(OTHER, USER)
        sid = sessions.create(other, 'demo', b'synthetic', 'draft', 'equipment')['id']
        sessions.update(sid, other, 1, lambda doc: doc.update(status='running'))
        sessions.create(TARGET, 'test', b'sample', 'draft', 'equipment')
        with patch.object(ai, '_store', None):
            purge_account(ISSUER, USER)
            self.assertIsNone(ai._store)
        self.assertEqual(sessions.read(sid, other)['status'], 'running')
        with closing(sessions.connect()) as db:
            self.assertEqual(db.execute('SELECT owner FROM sessions').fetchall(), [(other,)])
        self.assertFalse(lirki_api.chat_path().exists())

    def test_inflight_chat_defers_acknowledgement(self):
        target = self.access()
        with lirki_api.exclusive(TARGET), self.assertRaisesRegex(SessionError, 'analysis_busy'):
            purge_account(ISSUER, USER)
        purge_account(ISSUER, USER)
        self.assertTrue(target.closed)

    def test_report_and_catalog_cannot_publish_after_cleanup(self):
        self.enterContext(patch.object(reports, 'report_allowed', return_value=True))
        store = Conversations(lirki_api.chat_path())
        sid, _ = self.populate(store, self.access())
        ready, started, release = threading.Event(), threading.Event(), threading.Event()

        def catalog(snapshot, notify):
            started.set()
            release.wait(5)
            return {'direct_catalog': {'entries': []}}

        def inventory(gateway):
            ready.set()
            release.wait(5)
            return []

        sessions = ai.sessions()
        with patch.object(reports.data, 'inventory', inventory), ThreadPoolExecutor(1) as pool:
            try:
                sessions.start(sid, TARGET, 1, 'catalog', catalog)
                run = pool.submit(reports.generate_one, store, object(), time.time() + 172800, issuer=ISSUER)
                self.assertTrue(ready.wait(5) and started.wait(5))
                purge_account(ISSUER, USER)
            finally:
                release.set()
            self.assertFalse(run.result(timeout=5))
            self.assertTrue(sessions.worker.acquire(timeout=5))
            sessions.worker.release()
        with self.assertRaises(SessionError):
            sessions.read(sid, TARGET)
        with store.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM report_runs').fetchone()[0], 0)
