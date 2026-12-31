"""Verifica la duración, el aislamiento y la persistencia de las entregas."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from api.alarm_store import AlarmObservation, AlarmStore, DELIVERY_LEASE_SECONDS
from api.alarm_worker import evaluate_alarms, publish_episodes
from api.errors import ApiError

DEPLOYMENT = '112233445566'
OTHER = '112233445599'
MATCHED = AlarmObservation(True, 'threshold_above', 90, 32.0)
UNKNOWN = AlarmObservation(None, 'measurement_stale')
RECOVERED = AlarmObservation(False, 'threshold_normal', 115, 17.0)


class AlarmStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.filename = Path(temporary) / 'alarms.sqlite'
        self.store = AlarmStore(self.filename)
        self.specification = {'name': 'Temperatura alta', 'enabled': True,
                              'condition': {'kind': 'measurement_high', 'channel_id': 21, 'threshold': 28},
                              'pending_seconds': 15, 'recipient_ids': ['operator'], 'notify_recovery': True}

    def save(self, **values):
        return self.store.save_rule(DEPLOYMENT, None, 0, dict(self.specification, **values), 90)

    def record(self, rule, observation, now):
        self.store.record(DEPLOYMENT, rule['id'], rule['revision'], observation, now)

    def test_postgres_wait_does_not_hold_alarm_database_reader(self):
        for n in range(3):
            self.record(self.save(name=f'Sonda {n}', pending_seconds=0), MATCHED, 110)
        cursor = Mock()
        cursor.fetchone.side_effect = [(1,), (0,)]
        connection = Mock()
        connection.cursor.return_value = nullcontext(cursor)
        database = Mock()
        database.connection.return_value = nullcontext(connection)

        def reserve_writer(*args):
            with closing(sqlite3.connect(self.filename, timeout=0)) as writer:
                writer.execute('BEGIN EXCLUSIVE')
                writer.rollback()

        def publish(destination, sql, rows):
            first = next(rows)
            reserve_writer()
            self.assertEqual(len([first, *rows]), 3)

        cursor.execute.side_effect = reserve_writer
        with patch('api.alarm_worker.execute_values', side_effect=publish) as send:
            publish_episodes(self.store, database)
        send.assert_called_once()

    def test_remove_preserves_episodes_and_blocks_replays_and_cross_deployment_removal(self):
        rule = self.save(pending_seconds=0)
        self.record(rule, MATCHED, 110)
        key = rule['id']
        for who, rev in ((OTHER,1),(DEPLOYMENT,2)):
            with self.assertRaises(ApiError):
                self.store.remove_rule(who,key,rev,115)
        self.assertEqual(len(self.store.enabled_rules()),1)
        self.assertEqual(self.store.remove_rule(DEPLOYMENT,key,1,120),dict(id=key,removed=True))
        self.record(rule, MATCHED, 125)
        data = self.store.snapshot(DEPLOYMENT)
        self.assertEqual((data['rules'], data['active'], self.store.enabled_rules()), ([], [], []))
        self.assertEqual(data['history'][0]['closed_at'],120)
        self.assertEqual(data['history'][0]['name'], self.specification['name'])
        self.assertIsNone(self.store.claim_delivery(130))
        with self.assertRaises(ApiError):
            self.store.save_rule(DEPLOYMENT,key,2,self.specification,140)
        with self.assertRaises(ApiError):
            self.store.remove_rule(DEPLOYMENT,key,2,140)

    def test_unavailable_evidence_is_distinct_from_normal_without_opening_episode(self):
        rule = self.save()
        self.record(rule, UNKNOWN, 120)
        missing = AlarmStore(self.filename).snapshot(DEPLOYMENT)
        self.assertEqual(missing['active'], [])
        self.record(rule, RECOVERED, 135)
        normal = AlarmStore(self.filename).snapshot(DEPLOYMENT)
        self.assertEqual(normal['active'], [])
        self.assertEqual(missing['evaluations'][rule['id']]['status'], 'unavailable')
        self.assertEqual(missing['evaluations'][rule['id']]['reason'], 'measurement_stale')
        self.assertEqual(normal['evaluations'][rule['id']]['status'], 'normal')
        self.assertIsNone(self.store.claim_delivery(150))

    def test_failed_rule_does_not_block_next_rule_or_duplicate_deliveries(self):
        for index in range(3):
            self.save(name=f'Sensor {index}', pending_seconds=0)
        ids = [rule['id'] for _, rule, _ in self.store.enabled_rules()]
        sources = Mock()
        sources.observe.side_effect = [MATCHED, ValueError('invalid_observation'), MATCHED]
        evaluate_alarms(self.store, sources, 100)
        active = self.store.snapshot(DEPLOYMENT)['active']
        self.assertCountEqual([row['rule_id'] for row in active], [ids[0], ids[2]])
        sources.observe.side_effect = [MATCHED] * 3
        evaluate_alarms(self.store, sources, 115)
        self.assertEqual(len(self.store.snapshot(DEPLOYMENT)['active']), 3)
        self.assertTrue(all(self.store.claim_delivery(120) for _ in range(3)))
        self.assertIsNone(self.store.claim_delivery(120))

    def test_upgrade_preserves_pending_duration_until_activation(self):
        rule = self.save()
        with sqlite3.connect(self.filename) as conn:
            conn.execute('DROP TABLE evaluations')
            conn.execute('''CREATE TABLE evaluations(rule_id TEXT PRIMARY KEY REFERENCES rules(id),
                            checked_at INTEGER NOT NULL, pending_since INTEGER)''')
            conn.execute('INSERT INTO evaluations VALUES(?,100,100)', (rule['id'],))
        self.assertEqual(self.store.snapshot(DEPLOYMENT)['active'], [])
        self.record(rule, MATCHED, 115)
        snapshot = self.store.snapshot(DEPLOYMENT)
        self.assertEqual(snapshot['evaluations'][rule['id']]['status'], 'active')
        self.assertEqual(len(snapshot['active']), 1)

    def test_idle_delivery_queue_does_not_wait_for_a_writer(self):
        self.save()
        writer = sqlite3.connect(self.filename)
        self.addCleanup(writer.close)
        writer.execute('BEGIN IMMEDIATE')
        self.assertIsNone(self.store.claim_delivery(100))

    def test_idle_service_and_read_do_not_create_database(self):
        self.assertEqual(self.store.snapshot(DEPLOYMENT), {'rules': [], 'active': [], 'history': []})
        self.assertEqual(self.store.enabled_rules(), [])
        self.assertIsNone(self.store.claim_delivery(0))
        self.assertFalse(self.filename.exists())

    def test_lookback_starts_at_activation_or_condition_change(self):
        rule = self.save(enabled=False)
        self.assertEqual(self.store.enabled_rules(), [])
        rule = self.store.save_rule(DEPLOYMENT, rule['id'], 1, self.specification, 110)
        self.assertNotIn('enabled_at', rule)
        self.assertEqual(self.store.enabled_rules()[0][1]['enabled_at'], 110)
        renamed = dict(self.specification, name='Temperatura del motor')
        self.store.save_rule(DEPLOYMENT, rule['id'], 2, renamed, 120)
        self.assertEqual(self.store.enabled_rules()[0][1]['enabled_at'], 110)
        changed = dict(renamed, condition=dict(renamed['condition'], threshold=30))
        self.store.save_rule(DEPLOYMENT, rule['id'], 3, changed, 130)
        self.assertEqual(self.store.enabled_rules()[0][1]['enabled_at'], 130)

    def test_pending_restarts_after_unknown_or_interruption(self):
        rule = self.save()
        self.record(rule, MATCHED, 100)
        self.record(rule, UNKNOWN, 110)
        self.record(rule, MATCHED, 115)
        self.assertEqual(self.store.snapshot(DEPLOYMENT)['active'], [])
        AlarmStore(self.filename).record(DEPLOYMENT, rule['id'], 1, MATCHED, 250)
        self.assertEqual(self.store.snapshot(DEPLOYMENT)['active'], [])
        self.record(rule, MATCHED, 265)
        self.assertEqual(len(self.store.snapshot(DEPLOYMENT)['active']), 1)

    def test_recovery_follows_accepted_opening_once_after_restart(self):
        rule = self.save()
        self.record(rule, MATCHED, 100)
        self.record(rule, MATCHED, 115)
        active = self.store.snapshot(DEPLOYMENT)['active'][0]
        self.record(rule, UNKNOWN, 120)
        unknown = self.store.episode(DEPLOYMENT, active['id'])
        self.assertEqual((unknown['reason'], unknown['value'], unknown['observed_at']), ('measurement_stale', 32, 90))
        self.record(rule, RECOVERED, 130)
        self.record(rule, RECOVERED, 135)
        self.assertFalse(self.store.snapshot(DEPLOYMENT)['active'])
        worker = AlarmStore(self.filename)
        opening = worker.claim_delivery(136)
        self.assertEqual((opening['transition'], opening['attempts']), ('opened', 1))
        self.assertIsNone(worker.claim_delivery(137))
        worker.finish_delivery(opening['id'], 138, 'accepted', None)
        recovery = worker.claim_delivery(139)
        self.assertEqual(recovery['transition'], 'recovered')
        worker.finish_delivery(recovery['id'], 140, 'accepted', None)
        self.assertIsNone(worker.claim_delivery(141))
        self.assertEqual([(item['transition'], item['state']) for item in worker.episode(DEPLOYMENT, active['id'])['deliveries']],
                         [('opened', 'accepted'), ('recovered', 'accepted')])
        self.assertIsNone(worker.episode(OTHER, active['id']))

    def test_interrupted_mail_is_not_replayed(self):
        rule = self.save(pending_seconds=0)
        self.record(rule, MATCHED, 100)
        active = self.store.snapshot(DEPLOYMENT)['active'][0]
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(self.store.claim_delivery, (102, 102)))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.record(rule, RECOVERED, 120)
        worker = AlarmStore(self.filename)
        self.assertIsNone(worker.claim_delivery(102 + DELIVERY_LEASE_SECONDS))
        deliveries = worker.episode(DEPLOYMENT, active['id'])['deliveries']
        self.assertEqual([(row['state'], row['reason']) for row in deliveries],
                         [('unconfirmed', 'smtp_delivery_unconfirmed'), ('skipped', 'alarm_open_not_accepted')])

    def test_episode_counts_each_delivery_by_its_current_state(self):
        rule = self.save(pending_seconds=0, recipient_ids=['first', 'second', 'third'])
        self.record(rule, MATCHED, 100)
        episode = self.store.snapshot(DEPLOYMENT)['active'][0]
        self.assertEqual(episode['delivery_counts'], {'pending': 3})
        first = self.store.claim_delivery(101)
        self.store.finish_delivery(first['id'], 102, 'retry', 'smtp_unreachable', retry_at=110)
        second = self.store.claim_delivery(103)
        self.store.finish_delivery(second['id'], 104, 'accepted', None)
        third = self.store.claim_delivery(105)
        self.store.finish_delivery(third['id'], 106, 'failed', 'smtp_delivery_rejected')
        self.assertEqual(self.store.snapshot(DEPLOYMENT)['active'][0]['delivery_counts'],
                         {'accepted': 1, 'failed': 1, 'retry': 1})
        self.assertEqual(self.store.claim_delivery(110)['id'], first['id'])
        self.store.finish_delivery(first['id'], 111, 'accepted', None)
        active = self.store.snapshot(DEPLOYMENT)['active'][0]
        self.assertEqual(active['delivery_counts'], {'accepted': 2, 'failed': 1})
        self.assertEqual(active['delivery_statuses'], ['accepted', 'failed'])
        detail = self.store.episode(DEPLOYMENT, episode['id'])
        self.assertEqual(detail['delivery_counts'], active['delivery_counts'])
        self.assertEqual([row['attempts'] for row in detail['deliveries']], [2, 1, 1])

    def test_revision_disables_rule_without_fabricating_recovery(self):
        rule = self.save(pending_seconds=0)
        self.record(rule, MATCHED, 100)
        with self.assertRaises(ApiError) as conflict:
            self.store.save_rule(DEPLOYMENT, rule['id'], 0, self.specification, 110)
        self.assertEqual(conflict.exception.detail, 'alarm_rule_revision_conflict')
        disabled = self.store.save_rule(DEPLOYMENT, rule['id'], 1, dict(self.specification, enabled=False), 110)
        self.record(rule, MATCHED, 120)
        self.assertEqual(disabled['revision'], 2)
        self.assertFalse(self.store.enabled_rules())
        history = self.store.snapshot(DEPLOYMENT)['history'][0]
        self.assertEqual(history['close_reason'], 'rule_disabled')
        deliveries = self.store.episode(DEPLOYMENT, history['id'])['deliveries']
        self.assertEqual([(row['transition'], row['state']) for row in deliveries], [('opened', 'skipped')])
