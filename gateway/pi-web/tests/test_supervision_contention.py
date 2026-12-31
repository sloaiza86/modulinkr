"""Reproduce SQL03 con un escritor independiente y reinicios del visor."""
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
import unittest
from unittest.mock import Mock, patch

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / 'pi-service')]
import event_observer
from event_observer import EventObserver
from gateway_observations import GatewayObservations

START = 2_000_000_000


def snapshot(online):
    return {'state': {'service_online': True, 'lora_link': True,
                      'nodes': [{'origin': 7, 'delivery_online': online}]}}


class SupervisionContentionTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / 'buffer.db'
        self.side = Path(str(self.path) + '.viewer.pending.sqlite')
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.certificate = self.enterContext(patch.object(event_observer, 'viewer_certificate_observation',
                                                         return_value={'kind': 'unavailable'}))
        self.start()
        self.addCleanup(self.close)

    def start(self):
        self.events = EventObserver(self.path)
        self.metrics = GatewayObservations()

    def close(self):
        self.events.close()
        self.metrics.close()

    def restart(self):
        self.close()
        self.start()

    def record(self, second, state, notifications=()):
        self.events.record({'state': {'service_online': state}}, {'configured': True, 'connected': state},
                           notifications, START + second)

    def display(self, second, online):
        return self.metrics.record(self.path, snapshot(online), START + second)

    def transitions(self, code='communications.state'):
        return [(at - START, seen - START, json.loads(data)['current']) for at, seen, data in self.db.execute(
            'SELECT occurred_at, observed_at, data_json FROM operational_events WHERE code=? ORDER BY rowid', (code,))]

    def count(self):
        return self.db.execute('SELECT observed_at,online,total FROM gateway_display_status').fetchone()

    def maintenance_status(self, state):
        import maintenanceapi
        path = self.path.with_name('operation.json')
        path.write_text('{}')
        self.enterContext(patch.object(event_observer.events, 'MAINTENANCE_STATE', path))
        self.enterContext(patch.object(maintenanceapi, 'HELPER', path))
        self.enterContext(patch.object(maintenanceapi.netstatus, 'DB_PATH', self.path))
        operation = dict(id=uuid.uuid4().hex, target='web', state=state, requested_at=START)
        helper = self.enterContext(patch.object(maintenanceapi.subprocess, 'run'))
        helper.side_effect = lambda *a, **kw: Mock(returncode=0, stdout=json.dumps(dict(operation=operation)))
        return maintenanceapi, operation, helper

    def test_existing_restart_status_does_not_wait_for_or_request_a_write(self):
        api, op, _ = self.maintenance_status('pending')
        api.run('web', privileged=True)
        op['state'] = 'completed'
        self.events.maintenance()
        self.restart()
        self.db.execute('BEGIN IMMEDIATE')
        with patch.object(event_observer.events, 'append') as append:
            self.assertEqual(api.run('status')['operation'], op)
            self.events.maintenance()
            self.restart()
            op['state'] = 'timeout'
            self.events.maintenance()
            append.assert_not_called()
        self.assertEqual(self.db.execute("SELECT code FROM operational_events ORDER BY rowid").fetchall(),
                         [('web.restart.requested',), ('web.restart.confirmed',)])

    def test_restart_saved_once_after_contention_even_if_the_viewer_restarts(self):
        api, op, helper = self.maintenance_status('pending')
        self.record(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        start = time.monotonic()
        self.assertEqual(api.run('web', privileged=True)['operation'], op)
        self.restart()
        op['state'] = 'completed'
        self.events.maintenance()
        self.assertLess(time.monotonic() - start, 1)
        self.db.rollback()
        self.events.maintenance()
        self.events.maintenance()
        self.assertEqual([call.args[0][-1] for call in helper.call_args_list], ['web', 'status', 'status'])
        rows = self.db.execute("SELECT code, occurred_at, event_id FROM operational_events "
                               "WHERE source='web.operation' ORDER BY rowid").fetchall()
        self.assertEqual(rows[0][1], START)
        for stage, row in zip(('requested', 'confirmed'), rows, strict=True):
            self.assertEqual(row[0], 'web.restart.' + stage)
            self.assertEqual(row[2], uuid.uuid5(uuid.NAMESPACE_OID, 'maintenance:' + op['id'] + ':' + stage).hex)

    def test_a_late_confirmation_keeps_the_original_timeout(self):
        _, op, _ = self.maintenance_status('pending')
        self.events.maintenance()
        op['state'] = 'timeout'
        self.events.maintenance()
        self.restart()
        op['state'] = 'completed'
        self.events.maintenance()
        self.assertEqual(self.db.execute("SELECT code FROM operational_events ORDER BY rowid").fetchall(),
                         [('web.restart.requested',), ('web.restart.unconfirmed',), ('web.restart.confirmed',)])

    def test_airtime_window_skips_old_rows_and_keeps_each_counter_in_order(self):
        import netstatus
        from buffer import GatewayBuffer
        with closing(GatewayBuffer(str(self.path))) as store, patch.object(time, 'time', return_value=START):
            with self.db:
                self.db.executemany('INSERT INTO node_airtime VALUES(?,?,?)',
                                    ((i % 200 + 1, START - 4000 - i, i) for i in range(24000)))
                self.db.executemany('INSERT INTO node_airtime VALUES(?,?,?)',
                                    [(2, START-3600, 100), (1, START-3, 5), (2, START-1, 150),
                                     (1, START-2, 1), (2, START-1, 20), (1, START, 6),
                                     (2, START, 40), (255, START-1, 1), (3, START-25*3600-1, 1),
                                     (3, START-25*3600, 2)])
            token = netstatus._READ_CONN.set(self.db)
            self.addCleanup(netstatus._READ_CONN.reset, token)
            for conn in (self.db, store.conn):
                conn.set_progress_handler(lambda: 1, 5000)
            self.assertEqual(netstatus.duty_by_origin(), {1: 5/3000, 2: 70/3600000, 255: None})
            store.airtime_report(1, 10)
            self.assertEqual(self.db.execute('SELECT tx_ms FROM node_airtime WHERE t_recv<=?',
                                             (START-25*3600,)).fetchall(), [(2,)])

    def test_short_outage_and_notification_survive_restart_while_locked(self):
        self.record(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        item = dict(id='one', key='node.7.timeout', title='Timeout', severity='warning', at=START + 1,
                    detail='excluded-from-queue')
        start = time.monotonic()
        self.record(2, False, [item])
        self.assertLess(time.monotonic() - start, 1)
        self.restart()
        self.record(4, True, [item])
        self.record(6, None)
        self.assertEqual(self.transitions(), [(0, 0, True)])
        self.assertNotIn(b'excluded-from-queue', self.events.queue.pending.batch(1)[0][1])
        self.db.rollback()
        self.record(8, True)
        for code in ('communications.state', 'gateway.database.state'):
            self.assertEqual(self.transitions(code), [(0, 0, True), (2, 2, False), (4, 4, True)])
        self.assertEqual(self.db.execute("SELECT origin,occurred_at,observed_at FROM operational_events "
                                         "WHERE code='notification.event'").fetchall(), [(7, START + 1, START + 2)])
        self.assertFalse(self.events.queue.pending)

    def test_counter_coalesces_durably_without_inventing_samples(self):
        self.display(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        start = time.monotonic()
        self.display(2, False)
        self.assertLess(time.monotonic() - start, 1)
        self.display(4, True)
        self.display(6, False)
        self.assertEqual(len(self.metrics.counter), 1)
        self.assertEqual(self.count(), (START, 1, 1))
        self.restart()
        self.db.rollback()
        self.display(9, False)
        self.assertEqual(self.count(), (START + 6, 0, 1))
        self.assertEqual(self.db.execute('SELECT count(*) FROM gateway_observations').fetchone()[0], 1)
        self.assertFalse(self.metrics.counter)

    def test_new_database_blocked_on_first_poll_and_lost_ack(self):
        self.db.execute('BEGIN IMMEDIATE')
        self.record(0, True)
        self.record(2, False)
        self.record(2, True)
        self.certificate.return_value = {'kind': 'installed', 'value': START + 600, 'source_at': START + 300}
        self.record(3, True)
        self.db.rollback()
        with patch.object(self.events.queue.pending, 'confirm', side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.record(4, True)
        sequence = [(0, 0, True), (2, 2, False), (2, 2, True)]
        self.assertEqual(self.transitions(), sequence)
        self.restart()
        self.record(6, False)
        self.assertEqual(self.transitions(), sequence + [(6, 6, False)])
        self.assertEqual(self.db.execute("SELECT observed_at FROM operational_events "
                                         "WHERE code='viewer.certificate.observed' ORDER BY rowid").fetchall(),
                         [(START,), (START + 3,), (START + 6,)])

    def test_sample_and_latest_count_survive_lost_ack(self):
        self.display(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        sample = self.display(30, False)
        self.display(32, True)
        self.db.rollback()
        with patch.object(self.metrics.queue.pending, 'confirm', side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.display(34, True)
        self.restart()
        self.display(36, True)
        rows = self.db.execute('SELECT sample_id,ts,valid_until,nodes FROM gateway_observations ORDER BY id').fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1][:3], (sample['sample_id'], START + 30, START + 65))
        self.assertFalse(json.loads(rows[-1][3])[0]['available'])
        self.assertEqual(self.count(), (START + 32, 1, 1))
        self.assertFalse(self.metrics.queue.pending)
        self.assertFalse(self.metrics.counter)

    def test_pending_batch_rolls_back_before_retry(self):
        self.record(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        self.record(2, False)
        self.record(4, True)
        self.db.rollback()
        self.db.execute("CREATE TRIGGER reject_test BEFORE INSERT ON operational_events "
                        "WHEN NEW.code='gateway.database.state' BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.record(6, True)
        self.assertEqual(self.transitions(), [(0, 0, True)])
        self.assertEqual(len(self.events.queue.pending), 2)
        self.db.execute('DROP TRIGGER reject_test')
        self.record(8, True)
        self.assertEqual(self.transitions(), [(0, 0, True), (2, 2, False), (4, 4, True)])

    def test_no_writes_on_steady_state_and_permissions(self):
        self.record(0, True)
        self.display(0, True)
        self.assertEqual(self.side.stat().st_mode & 0o777, 0o600)
        before = self.db.execute('PRAGMA data_version').fetchone()
        with patch.object(self.events.queue, 'write', side_effect=AssertionError), \
                patch.object(self.metrics.queue, 'write', side_effect=AssertionError):
            self.record(2, True)
            self.display(2, True)
            self.record(4, None)
        self.assertEqual(self.db.execute('PRAGMA data_version').fetchone(), before)
        self.close()
        self.side.chmod(0o644)
        with self.assertRaises(PermissionError):
            self.record(6, False)
        with self.assertRaises(PermissionError):
            self.display(6, False)
        self.side.unlink()
        self.side.symlink_to(self.path)
        with self.assertRaises(PermissionError):
            self.record(8, False)

    def test_queue_pressure_and_recovery_preserve_accepted_changes(self):
        self.record(0, True)
        self.events.queue.pending.maxlen = 2
        self.db.execute('BEGIN IMMEDIATE')
        with self.assertLogs(event_observer.LOG, level='WARNING') as logs:
            self.record(2, False)
            self.record(4, True)
            with self.assertRaisesRegex(RuntimeError, 'supervision_event_queue_full'):
                self.record(6, False)
        self.assertIn('event=inbox.high', str(logs.output))
        self.assertIn('event=inbox.full', str(logs.output))
        self.db.rollback()
        self.record(8, False)
        self.assertEqual(self.transitions(), [(0, 0, True), (2, 2, False), (4, 4, True), (8, 8, False)])

    def test_replacement_does_not_inherit_the_old_buffers_history(self):
        self.record(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        self.record(2, False)
        self.db.rollback()
        self.db.close()
        self.path.rename(self.path.with_suffix('.old'))
        with sqlite3.connect(self.path) as replacement:
            self.record(4, True)
            self.assertEqual(replacement.execute("SELECT observed_at FROM operational_events "
                                                "WHERE code='communications.state'").fetchall(), [(START + 4,)])

    def test_fifo_survives_clock_adjustment_and_batch_boundary(self):
        self.record(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        self.record(6, False)
        self.record(2, True)
        self.record(4, False)
        self.db.rollback()
        with patch.object(event_observer, 'EVENT_BATCH', 2):
            self.record(9, False)
            self.assertEqual(len(self.events.queue.pending), 1)
            self.record(10, False)
        self.assertEqual(self.transitions(), [(0, 0, True), (6, 6, False), (2, 2, True), (4, 4, False)])

    def test_sample_backlog_does_not_delay_latest_display(self):
        self.display(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        self.display(30, True)
        self.display(60, False)
        self.display(90, True)
        self.display(92, False)
        self.db.rollback()
        with patch('gateway_observations.SAMPLE_BATCH', 1):
            self.display(94, False)
            self.assertEqual(self.count(), (START + 92, 0, 1))
            self.assertEqual(len(self.metrics.queue.pending), 2)
            self.display(96, False)
            self.display(98, False)
        self.assertEqual(self.count(), (START + 92, 0, 1))
        self.assertEqual(self.db.execute('SELECT ts FROM gateway_observations ORDER BY id').fetchall(),
                         [(START + n,) for n in (0, 30, 60, 90)])

    def test_commit_conflict_keeps_both_writes_for_retry(self):
        self.db.execute('PRAGMA journal_mode=DELETE')
        self.record(0, True)
        self.display(0, True)
        self.db.execute('BEGIN')
        self.count()
        self.record(2, False)
        self.display(2, False)
        self.assertEqual(self.transitions(), [(0, 0, True)])
        self.assertEqual(self.count(), (START, 1, 1))
        self.db.rollback()
        self.record(4, False)
        self.display(4, False)
        self.assertEqual(self.transitions(), [(0, 0, True), (2, 2, False)])
        self.assertEqual(self.count(), (START + 2, 0, 1))

    def test_interruption_between_acks_leaves_newest_sample_for_replay(self):
        self.display(0, True)
        self.db.execute('BEGIN IMMEDIATE')
        self.display(2, False)
        self.display(30, True)
        self.db.rollback()
        with patch.object(self.metrics.queue.pending, 'confirm', side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.display(32, True)
        self.assertFalse(self.metrics.counter)
        self.assertEqual(len(self.metrics.queue.pending), 1)
        self.restart()
        self.display(34, True)
        self.assertEqual(self.count(), (START + 30, 1, 1))
        self.assertEqual(self.db.execute('SELECT ts FROM gateway_observations ORDER BY id').fetchall(),
                         [(START,), (START + 30,)])

    def test_latest_display_follows_capture_order_when_clock_moves_back(self):
        self.display(30, True)
        self.db.execute('BEGIN IMMEDIATE')
        self.display(1, False)
        self.db.rollback()
        self.display(3, False)
        self.assertEqual(self.count(), (START + 1, 0, 1))

    @staticmethod
    def notices(count):
        return [dict(id=str(n), key='node.7.timeout', title='Aviso de prueba', severity='warning',
                     at=START-5000+n) for n in range(count)]

    def notification_times(self):
        return self.db.execute("SELECT occurred_at, observed_at FROM operational_events "
                               "WHERE source='supervision.notification' ORDER BY rowid").fetchall()

    def test_startup_filters_known_ids_before_resolving_identity(self):
        notices = self.notices(5000)
        events = event_observer.events
        with self.db:
            events.initialize(self.db)
            self.db.executemany("""INSERT INTO operational_events
                (event_id,occurred_at,observed_at,origin,code,level,source,data_json)
                VALUES(?,?,?,7,'notification.event','warning','supervision.notification','{}')""",
                ((uuid.uuid5(uuid.NAMESPACE_OID, 'notification:' + n['id']).hex, n['at'], START-1)
                 for n in notices[:-1]))
        with patch.object(events, 'historical_uid', wraps=events.historical_uid) as lookup:
            self.record(0, True, notices + [notices[-1]])
            self.events.drain(threading.Event(), 30)
            self.assertEqual(lookup.call_count, 1)
        self.assertEqual(self.notification_times(), [(n['at'], START-1) for n in notices[:-1]] + [(START-1, START)])
        self.assertFalse(self.events.queue.pending)

    def test_new_and_legacy_bulk_resume_with_original_times(self):
        notices = self.notices(5000)
        self.db.execute('BEGIN IMMEDIATE')
        self.record(0, True, notices)
        self.assertEqual(len(self.events.queue.pending), 1)
        self.db.rollback()
        self.restart()
        self.record(2, False, notices)
        _, result = self.events._reader
        result.result(timeout=10)
        self.record(2, False, notices)
        self.assertEqual(len(self.notification_times()), event_observer.NOTIFICATION_BATCH)
        self.assertEqual(self.transitions(), [(0, 0, True)])
        self.restart()
        self.record(4, True, notices)
        self.events.drain(threading.Event(), 30)
        self.assertFalse(self.events.queue.pending)
        self.assertEqual(self.notification_times(), [(n['at'], START) for n in notices])
        self.assertEqual(self.transitions(), [(0, 0, True), (2, 2, False), (4, 4, True)])
        self.assertEqual(self.db.execute("SELECT observed_at FROM operational_events "
                         "WHERE code='viewer.certificate.observed' ORDER BY rowid").fetchall(),
                         [(START,), (START+2,), (START+4,)])
        self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchone(), ('ok',))

    def test_legacy_partial_commit_then_lost_final_ack(self):
        notices = self.notices(2 * event_observer.NOTIFICATION_BATCH + 1)
        queue = event_observer.ViewerQueue(self.path, 'viewer.events', 4096)
        try:
            self.assertTrue(queue.pending.append(dict(token=uuid.uuid4().hex, at=START, session=uuid.uuid4().hex,
                states={'gateway.service': True}, notifications=notices, certificate={'kind':'unavailable'})))
        finally:
            queue.close()
        self.record(1, False, notices)
        self.assertTrue(event_observer._marker(self.db).endswith(':partial'))
        self.db.execute('BEGIN IMMEDIATE')
        self.record(2, True, notices)
        self.db.rollback()
        self.restart()
        self.record(3, True, notices)
        self.assertEqual(len(self.notification_times()), len(notices)-1)
        with patch.object(self.events.queue.pending, 'confirm', side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.record(4, True, notices)
        self.restart()
        self.record(5, False, notices)
        self.assertFalse(self.events.queue.pending)
        self.assertEqual(self.notification_times(), [(n['at'], START) for n in notices])
        self.assertEqual(self.transitions(), [(s, s, v) for s,v in ((0,True), (1,False), (2,True), (5,False))])
        self.assertEqual(self.db.execute("SELECT observed_at FROM operational_events "
                         "WHERE code='viewer.certificate.observed' ORDER BY rowid").fetchall(),
                         [(START,), (START+1,), (START+3,), (START+5,)])

    def test_legacy_marker_beyond_current_batch(self):
        self.record(0, True)
        queue = self.events.queue.pending
        for n in range(32):
            token = uuid.uuid4().hex
            self.assertTrue(queue.append(dict(token=token, at=START+n, session=None, states={},
                notifications=[], certificate={'kind':'unavailable'})))
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO operational_checkpoints VALUES(?,?,?)',
                            ('viewer.events.applied', token, START+31))
        self.restart()
        self.record(32, False)
        self.events.drain(threading.Event(), 2)
        self.assertFalse(self.events.queue.pending)
        self.assertEqual(self.db.execute("SELECT observed_at FROM operational_events "
                         "WHERE code='viewer.certificate.observed' ORDER BY rowid").fetchall(),
                         [(START,), (START+32,)])

    def test_partial_batch_does_not_follow_replaced_database(self):
        notices = self.notices(70)
        self.record(0, True, notices)
        self.assertTrue(self.events.queue.pending)
        self.db.close()
        old = self.path.with_suffix('.previous')
        self.path.rename(old)
        replacement = sqlite3.connect(self.path)
        self.addCleanup(replacement.close)
        self.record(2, False, notices[-1:])
        self.assertEqual(replacement.execute("SELECT observed_at FROM operational_events "
                         "WHERE source='supervision.notification'").fetchall(), [(START+2,)])
        replacement.close()
        self.path.rename(self.path.with_suffix('.replacement'))
        old.rename(self.path)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.record(4, False)
        self.events.drain(threading.Event(), 3)
        self.assertEqual(self.notification_times(), [(n['at'], START) for n in notices])

    def test_sql_failure_preserves_direct_transition_until_recovery(self):
        self.record(0, True)
        self.db.execute("""CREATE TRIGGER reject_test BEFORE INSERT ON operational_events
            WHEN NEW.code='communications.state' BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.record(2, False, self.notices(1))
        self.assertTrue(self.events.queue.pending)
        self.db.execute('DROP TRIGGER reject_test')
        self.restart()
        self.record(4, True)
        self.assertEqual(self.transitions(), [(0,0,True), (2,2,False), (4,4,True)])
        self.assertEqual(self.notification_times(), [(START-5000, START+2)])

    def test_phase_logs_do_not_contain_notice_values(self):
        with patch.object(event_observer, 'SLOW_SECONDS', 0), self.assertLogs(event_observer.LOG) as output:
            self.record(0, True, self.notices(1))
            self.display(0, True)
        lines = ' '.join(output.output)
        for part in ('notification_filter', 'operation=events_startup', 'operation=sample_record',
                     'cpu_ms=', 'filter_ms=', 'sql_ms=', 'open_ms=', 'wait_ms=', 'apply_ms=', 'commit_ms=', 'close_ms='):
            self.assertIn(part, lines)
        for private in ('Aviso de prueba', 'node.7.timeout', self.events.session, str(self.path)):
            self.assertNotIn(private, lines)

    def test_locked_filter_preserves_notice_and_waits_for_next_poll(self):
        self.record(0, True)
        self.db.execute('PRAGMA journal_mode=DELETE')
        self.db.execute('BEGIN EXCLUSIVE')
        self.record(2, False, self.notices(1))
        self.assertEqual(len(self.events.queue.pending), 1)
        with patch.object(self.events.queue, 'write', side_effect=AssertionError):
            self.events.drain(threading.Event(), 1)
        self.db.rollback()
        self.restart()
        self.record(4, True)
        self.assertEqual(self.notification_times(), [(START-5000, START+2)])
        self.assertEqual(self.transitions(), [(0, 0, True), (2, 2, False), (4, 4, True)])
        self.assertFalse(self.events.queue.pending)

    def test_prefilter_checks_stable_id_after_time_change_and_purge(self):
        notices = self.notices(260)
        self.record(0, True, notices)
        self.events.drain(threading.Event(), 10)
        self.assertEqual(len(self.notification_times()), 260)
        self.restart()
        with self.db:
            self.db.execute("DELETE FROM operational_events WHERE source='supervision.notification' "
                            "AND occurred_at=?", (notices[9]['at'],))
        changed = list(notices)
        changed[0] = dict(changed[0], at=START, key='node.8.timeout')
        with patch.object(event_observer.events, 'historical_uid',
                          wraps=event_observer.events.historical_uid) as lookup:
            self.record(3, False, changed)
            self.events.drain(threading.Event(), 10)
            self.assertEqual(lookup.call_count, 1)
        self.assertEqual(len(self.notification_times()), 260)
        self.assertEqual(self.notification_times()[-1], (notices[9]['at'], START+3))
        self.assertEqual(self.notification_times()[0], (notices[0]['at'], START))

    def test_blocked_reader_does_not_suspend_polling_or_follow_replacement(self):
        started, release = threading.Event(), threading.Event()
        select = event_observer._Read.select

        def pause(read, conn, sql, args=()):
            if not started.is_set():
                started.set()
                if not release.wait(5):
                    raise TimeoutError
            return select(read, conn, sql, args)

        notices = self.notices(500)
        with patch.object(event_observer._Read, 'select', pause):
            try:
                self.record(0, True, notices)
                self.assertTrue(started.wait(2))
                _, result = self.events._reader
                self.record(1, False, notices)
                self.record(2, True, notices)
                self.assertEqual(len(self.events.queue.pending), 3)
                self.assertFalse(result.done())
                self.db.close()
                old = self.path.with_suffix('.first')
                self.path.rename(old)
                replacement = sqlite3.connect(self.path)
                self.addCleanup(replacement.close)
                self.record(3, False, notices[-1:])
                self.assertEqual(replacement.execute("SELECT COUNT(*) FROM operational_events "
                                 "WHERE source='supervision.notification'").fetchone(), (1,))
            finally:
                release.set()
        with self.assertRaises(InterruptedError):
            result.result(timeout=3)
        replacement.close()
        self.path.rename(self.path.with_suffix('.replacement'))
        old.rename(self.path)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.record(4, False)
        self.events.drain(threading.Event(), 10)
        self.assertEqual(self.transitions(), [(0,0,True), (1,1,False), (2,2,True), (4,4,False)])
        self.assertEqual(self.notification_times(), [(n['at'], START) for n in notices])

    def test_busy_read_resumes_at_failed_group_and_busy_writer_keeps_filter(self):
        notices = self.notices(500)
        self.record(0, True)
        select = event_observer._Read.select
        checked = []
        def block_group(read, conn, sql, args=()):
            if sql.startswith('SELECT event_id FROM operational_events WHERE event_id IN'):
                checked.append(tuple(args))
                if len(checked) == 2:
                    error = sqlite3.OperationalError('busy')
                    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
                    raise error
            return select(read, conn, sql, args)

        with patch.object(event_observer._Read, 'select', block_group), \
                patch.object(uuid, 'uuid5', wraps=uuid.uuid5) as generate:
            self.record(1, True, notices)
            self.events.drain(threading.Event(), 5)
            self.assertEqual(len(checked), 2)
            self.db.execute('BEGIN IMMEDIATE')
            self.record(2, True, notices)
            self.events.drain(threading.Event(), 5)
            self.assertEqual(checked[1], checked[2])
            self.assertEqual(len(checked), 5)
            self.assertFalse(self.notification_times())
            self.db.rollback()
            self.record(3, True, notices)
            self.events.drain(threading.Event(), 5)
            self.assertEqual(len(checked), 5)
            self.assertEqual(generate.call_count, len(notices))
        self.assertEqual(self.notification_times(), [(n['at'], START+1) for n in notices])

    def test_buffer_totals_and_oldest_share_snapshot(self):
        import systemapi
        with self.db:
            self.db.execute('CREATE TABLE buffer(t_recv REAL, published INTEGER)')
            self.db.executemany('INSERT INTO buffer VALUES(?,?)', [(10,1), (12,0), (15,0)])
        trace = []
        def totals(conn):
            self.assertTrue(conn.in_transaction)
            conn.set_trace_callback(trace.append)
            conn.execute('SELECT t_recv FROM buffer LIMIT 1').fetchone()
            with self.db:
                self.db.execute('UPDATE buffer SET published=1')
            return 3, 2
        with patch.object(systemapi.netstatus, 'DB_PATH', str(self.path)), \
                patch.object(systemapi.netstatus, 'gateway_link_state', return_value={'service_online': True}), \
                patch.object(systemapi.buffer, 'buffer_totals', side_effect=totals, create=True):
            result = systemapi.local_status(START)['buffer']
            self.assertEqual((result['total'], result['pending'], result['oldest_pending']), (3, 2, 12))
        self.assertTrue(any('MIN(t_recv)' in sql for sql in trace))
        trace.clear()
        def empty(conn):
            conn.set_trace_callback(trace.append)
            return 3, 0
        with patch.object(systemapi.netstatus, 'DB_PATH', str(self.path)), \
                patch.object(systemapi.netstatus, 'gateway_link_state', return_value={'service_online': True}), \
                patch.object(systemapi.buffer, 'buffer_totals', side_effect=empty, create=True):
            result = systemapi.local_status(START+2)['buffer']
            self.assertEqual((result['pending'], result['oldest_pending']), (0, None))
        self.assertFalse(any('MIN(t_recv)' in sql for sql in trace))
