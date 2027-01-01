"""Ejercita revisión, autorización y rollback con el adaptador del Gateway y las operaciones de la VM."""
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB.parents[1] / 'server'))
import cloud_runtime
import dataapi
from cloud_client import CloudError, CloudSettings
from api import operation_routes as operations
from api.context import database_context, principal_context, registry_context
from api.errors import ApiError
from api.identities import IdentityRegistry, Principal


class Cursor:
    def __init__(self, conn): self.conn, self.cur = conn, conn.db.cursor()
    def __enter__(self): return self
    def __exit__(self, *args): self.cur.close()
    def execute(self, sql, params=()):
        self.conn.sql.append(sql)
        if 'has_table_privilege' in sql:
            self.cur.execute('SELECT ?', (int(self.conn.can_delete),)); return
        if 'ANY(%s)' in sql:
            ids, *rest = params
            sql = sql.replace('= ANY(%s)', ' IN (' + ','.join('%s' for _ in ids) + ')').replace('=ANY(%s)', ' IN (' + ','.join('%s' for _ in ids) + ')')
            params = (*ids, *rest)
        self.cur.execute(sql.replace('%s', '?'), params)
    def fetchone(self): return self.cur.fetchone()
    def fetchall(self):
        if self.conn.fail_after_delete and any(s.startswith('DELETE') for s in self.conn.sql):
            raise sqlite3.OperationalError('simulated failure')
        return self.cur.fetchall()


class Conn:
    def __init__(self, db, can_delete=True, fail_after_delete=False):
        self.db, self.can_delete, self.fail_after_delete = db, can_delete, fail_after_delete
        self.sql, self.closed, self.session = [], False, None
    def set_session(self, **kwargs):
        self.session = kwargs
        self.db.execute('PRAGMA query_only = ' + ('ON' if kwargs['readonly'] else 'OFF'))
    def __enter__(self): self.db.__enter__(); return self
    def __exit__(self, *args): return self.db.__exit__(*args)
    def cursor(self): return Cursor(self)
    def close(self): self.closed = True


class QuarantineDeleteTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:'); self.addCleanup(self.db.close)
        self.db.executescript("""CREATE TABLE quarantine(quarantine_id INTEGER PRIMARY KEY, origin, reason);
            CREATE TABLE samples(sample_id INTEGER PRIMARY KEY, value);
            INSERT INTO samples VALUES(1, 42);
            INSERT INTO quarantine VALUES(1,1,'length_mismatch'),(2,2,'unknown_node'),
                (3,2,'unknown_node'),(4,1,'no_channels');""")
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.registry = IdentityRegistry(Path(temporary.name) / 'registry.sqlite')
        self.request = SimpleNamespace(state=SimpleNamespace(identity_subject='synthetic-subject'), headers={'x-modulinkr-quarantine':'1'}, cookies={'modulinkr_s':'session-a'})
        self.connections = []; self.can_delete = True; self.fail_after_delete = False
        def connection(deployment):
            self.assertEqual(deployment, '010203040506')
            connection = Conn(self.db, self.can_delete, self.fail_after_delete)
            self.connections.append(connection); return connection
        for variable, value in ((principal_context, Principal('a'*64,'010203040506','010203040506','gateway_api')),
                                (database_context, SimpleNamespace(connection=connection)),
                                (registry_context, self.registry)):
            token = variable.set(value); self.addCleanup(variable.reset, token)
        def request(method, path, body, actor, **options):
            self.assertEqual(method, 'POST')
            try:
                if path == 'quarantine/deletion-plans':
                    return operations.prepare_deletion(operations.DeletionRequest(**body),
                        SimpleNamespace(headers={'x-modulinkr-actor':actor}))
                return operations.confirm_deletion(operations.DeletionConfirmation(**body),
                    SimpleNamespace(headers={'x-modulinkr-actor':actor}))
            except ApiError as error:
                raise CloudError(error.detail, error.status_code) from None
            except sqlite3.Error:
                raise CloudError('api_unavailable') from None
        for patcher in (patch.dict(os.environ, {'MODULINKR_WEB_USER':'operator'}),
                        patch.object(cloud_runtime, '_settings', CloudSettings('https://api.example.test/api/v1','/missing/cert','/missing/key')),
                        patch.object(cloud_runtime, 'request', side_effect=request)):
            patcher.start(); self.addCleanup(patcher.stop)

    def prepare(self, body): return dataapi.preparar_borrado_cuarentena(body, self.request)
    def confirm(self, token, request=None):
        return dataapi.confirmar_borrado_cuarentena({'token':token}, request or self.request)
    def remaining(self): return [r[0] for r in self.db.execute('SELECT quarantine_id FROM quarantine ORDER BY 1')]
    def mutate(self, sql):
        self.db.execute('PRAGMA query_only = OFF'); self.db.execute(sql); self.db.commit()
    def plans(self):
        with self.registry.connection() as conn: return conn.execute('SELECT count(*) FROM deletion_plans').fetchone()[0]

    def test_only_confirmed_deletion_identifies_the_authenticated_actor(self):
        with self.assertNoLogs(dataapi.LOG, level='INFO'):
            self.prepare({'scope':'all'})
            self.assertEqual(self.remaining(), [1,2,3,4])
            plan = self.prepare({'scope':'selected', 'ids':['2','3']})
            with patch.object(self.request.state, 'identity_subject', None):
                with self.assertRaises(HTTPException) as denied:
                    self.confirm(plan['token'])
                self.assertEqual(denied.exception.status_code, 403)
            with patch.object(cloud_runtime, 'request', side_effect=CloudError('permission_denied', 403)):
                with self.assertRaises(HTTPException) as denied:
                    self.confirm(plan['token'])
                self.assertEqual(denied.exception.status_code, 403)
            self.assertEqual(self.remaining(), [1,2,3,4])
        with self.assertLogs(dataapi.LOG, level='INFO') as captured:
            self.assertEqual(self.confirm(plan['token']), {'deleted':2, 'reviewed':2, 'skipped':0})
            with self.assertRaises(HTTPException) as replay:
                self.confirm(plan['token'])
            self.assertEqual(replay.exception.status_code, 409)
        self.assertEqual(self.remaining(), [1,4])
        self.assertEqual([entry.getMessage() for entry in captured.records],
                         ['event=quarantine.deletion_confirmed actor=synthetic-subject reviewed=2 deleted=2'])

    def test_selected_only_deletes_reviewed_ids_and_preserves_samples(self):
        plan = self.prepare({'scope':'selected', 'ids':['2','2','3']})
        self.assertEqual(plan['count'], 2)
        self.assertEqual(self.remaining(), [1,2,3,4])
        self.assertEqual(self.confirm(plan['token']), {'deleted':2, 'reviewed':2, 'skipped':0})
        self.assertEqual(self.remaining(), [1,4])
        self.assertEqual(self.db.execute('SELECT value FROM samples').fetchone()[0], 42)

    def test_filtered_scope_is_complete_and_does_not_include_new_arrivals(self):
        plan = self.prepare({'scope':'filtered', 'origin':2, 'motivo':'unknown_node'})
        self.mutate("INSERT INTO quarantine VALUES(5,2,'unknown_node')")
        self.confirm(plan['token'])
        self.assertEqual(self.remaining(), [1,4,5])

    def test_all_scope_does_not_include_new_arrivals(self):
        plan = self.prepare({'scope':'all'})
        self.mutate("INSERT INTO quarantine VALUES(5,1,'no_channels')")
        self.confirm(plan['token'])
        self.assertEqual(self.remaining(), [5])

    def test_materialized_or_reinserted_rows_are_not_deleted_again(self):
        plan = self.prepare({'scope':'all'})
        self.mutate('DELETE FROM quarantine WHERE quarantine_id=2')
        self.mutate("INSERT INTO quarantine VALUES(5,2,'unknown_node')")
        result = self.confirm(plan['token'])
        self.assertEqual((result['deleted'], result['skipped']), (3,1))
        self.assertEqual(self.remaining(), [5])

    def test_token_is_single_use_and_session_bound(self):
        plan = self.prepare({'scope':'all'})
        other = SimpleNamespace(state=self.request.state, headers=self.request.headers, cookies={'modulinkr_s':'session-b'})
        with self.assertRaises(HTTPException): self.confirm(plan['token'], other)
        self.confirm(plan['token'])
        with self.assertRaises(HTTPException): self.confirm(plan['token'])

    def test_expired_review_cannot_delete(self):
        plan = self.prepare({'scope':'all'})
        with self.registry.connection() as conn: conn.execute('UPDATE deletion_plans SET expires_at=0')
        with self.assertRaises(HTTPException): self.confirm(plan['token'])
        self.assertEqual(self.remaining(), [1,2,3,4])

    def test_changed_api_cannot_receive_a_previous_review(self):
        plan = self.prepare({'scope':'all'})
        before = len(self.connections)
        cloud_runtime.set_url('https://other.example.test/api/v1')
        with self.assertRaises(HTTPException) as caught: self.confirm(plan['token'])
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self.remaining(), [1,2,3,4])
        self.assertEqual(len(self.connections), before)

    def test_missing_auth_cookie_or_header_is_rejected_before_database_access(self):
        for request in [SimpleNamespace(headers={}, cookies=self.request.cookies),
                        SimpleNamespace(headers=self.request.headers, cookies={})]:
            with self.assertRaises(HTTPException): dataapi.preparar_borrado_cuarentena({'scope':'all'}, request)
        with patch.object(self.request.state, 'identity_subject', None):
            with self.assertRaises(HTTPException): self.prepare({'scope':'all'})
        self.assertEqual(self.connections, [])

    def test_readonly_role_cannot_prepare_deletion(self):
        self.can_delete = False
        with self.assertRaises(HTTPException) as error: self.prepare({'scope':'all'})
        self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(self.plans(), 0)

    def test_invalid_and_unfiltered_requests_are_rejected(self):
        cases = [{'scope':'filtered','origin':0,'motivo':''},
                 {'scope':'filtered','origin':True,'motivo':''},
                 {'scope':'filtered','origin':2,'motivo':"x' OR true"},
                 {'scope':'selected','ids':[]}, {'scope':'selected','ids':['-1']},
                 {'scope':'selected','ids':['1' * 5000]}, {'scope':'all','origin':1},
                 {'scope':'selected','ids':['1']*51}]
        for case in cases:
            with self.subTest(case=str(case)[:100]):
                with self.assertRaises(HTTPException): self.prepare(case)
        self.assertEqual(self.connections, [])

    def test_empty_and_oversized_reviews_require_a_different_scope(self):
        with self.assertRaises(HTTPException): self.prepare({'scope':'selected','ids':['99']})
        with patch.object(operations, 'MAX_DELETION_ROWS', 2):
            with self.assertRaises(HTTPException): self.prepare({'scope':'all'})
        self.assertEqual(self.plans(), 0)

    def test_database_failure_rolls_back_and_does_not_allow_replay(self):
        plan = self.prepare({'scope':'all'}); self.fail_after_delete = True
        with self.assertRaises(HTTPException) as caught: self.confirm(plan['token'])
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(self.remaining(), [1,2,3,4])
        with self.assertRaises(HTTPException): self.confirm(plan['token'])
        self.assertTrue(all(c.closed for c in self.connections))

    def test_read_and_delete_use_separate_transaction_modes(self):
        plan = self.prepare({'scope':'all'}); self.confirm(plan['token'])
        self.assertTrue(self.connections[0].session['readonly'])
        self.assertFalse(self.connections[1].session['readonly'])

    def test_permission_scripts_grant_delete_only_on_quarantine(self):
        firmware = WEB.parents[1]
        for filename in ('server/db/migrations/004_quarantine_delete.sql', 'server/lib/database.sh', 'server/api/database_role.sql'):
            text = (firmware/filename).read_text()
            if filename == 'server/api/database_role.sql':
                self.assertIn("GRANT DELETE ON %I.quarantine", text)
                self.assertIn("'INSERT,UPDATE,DELETE'", text)
                self.assertNotIn('GRANT DELETE ON ALL', text)
                continue
            deletes = [line.strip() for line in text.splitlines() if line.strip().startswith('GRANT DELETE')]
            self.assertEqual(len(deletes), 1)
            self.assertIn('quarantine', deletes[0])
            self.assertNotIn('GRANT DELETE ON ALL', text)
            self.assertNotIn('GRANT TRUNCATE', text)


if __name__ == '__main__': unittest.main()
