"""Comprueba el estado y las rutas con el buffer real y un reloj controlado."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB.parent / "pi-service"))
from buffer import GatewayBuffer
import identity
spec = importlib.util.spec_from_file_location("delivery_netstatus", WEB / "netstatus.py")
net = importlib.util.module_from_spec(spec)
spec.loader.exec_module(net)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.buf = GatewayBuffer(str(Path(self.tmp.name) / "buffer.db"))
        self.addCleanup(self.buf.close)
        self.now = 10000
        for target, attribute, value in [
            (net, "DB_PATH", str(Path(self.tmp.name) / "buffer.db")),
            (net.time, "time", lambda: self.now),
        ]:
            p = patch.object(target, attribute, value)
            p.start()
            self.addCleanup(p.stop)
        self.link(True)
        self.buf.status_update(1, "BEACON", parent_id=255, hop_count=1)
        self.buf.nbiot_update(1, 3, 20)
        self.buf.status_update(2, "BEACON", parent_id=1, hop_count=2)

    def link(self, radio):
        self.buf.status_heartbeat(radio, True, True)

    def publish(self, origin=2, publisher=1, age=0):
        self.buf.nbiot_last_update(origin, self.now - age, "[24.5]", publisher)
        self.buf.mqtt_seen(publisher)

    def nodes(self):
        return {n["origin"]: n for n in net.network_state()["nodes"]}

    def edge(self, origin, target):
        return next(e for e in net.topology()["edges"] if e["from"] == origin and e["to"] == target)

    def test_cellular_sample_does_not_erase_recent_lora_connectivity(self):
        self.buf.observe_route(1,self.now,10,"lora",255,[1,255],self.now,self.now)
        self.now += 1
        self.publish(origin=1,publisher=1)
        self.buf.observe_route(1,self.now,11,"nbiot",1,[1],self.now,self.now)
        state = self.nodes()[1]
        self.assertEqual(state["transport"], "nbiot")
        self.assertTrue(state["lora_route_online"])
        self.assertTrue(state["mqtt_recent"])
        self.now += 135
        self.link(True)
        self.assertFalse(self.nodes()[1]["lora_route_online"])

    def test_exact_publication_time_and_relay_expiry(self):
        self.now += 400
        self.link(False)
        self.publish()
        published = self.now
        for delta in (0.01, 2.04):
            self.now = published + delta
            n = self.nodes()[1]
            self.assertEqual(n["last_activity_at"], published)
            self.assertTrue(n["relay_active"])
        self.now = published + 46
        self.link(False)
        self.assertFalse(self.nodes()[1]["relay_active"])
        self.publish(origin=1)
        self.assertFalse(self.nodes()[1]["relay_active"])

    def test_disconnect_relay_expiry_and_recovery(self):
        self.assertTrue(self.nodes()[2]["lora_route_online"])
        self.now += 1
        self.link(False)
        self.publish()
        nodes = self.nodes()
        self.assertEqual(nodes[2]["role"], "node")
        self.assertEqual(nodes[2]["transport"], "relay")
        self.assertFalse(nodes[2]["online"])
        self.assertTrue(nodes[2]["delivery_online"])
        self.assertTrue(nodes[1]["mqtt_recent"])
        self.assertEqual(self.edge(2, 1)["relation"], "delivery")
        self.assertTrue(self.edge(1, "cellular")["online"])
        self.now += 400
        self.link(False)
        self.assertFalse(self.nodes()[2]["delivery_online"])
        self.assertFalse(self.edge(2, 1)["online"])
        self.assertFalse(self.edge(1, "cellular")["online"])
        self.link(True)
        self.buf.status_update(1, "BEACON", parent_id=255)
        self.buf.status_update(2, "BEACON", parent_id=1)
        self.assertEqual(self.nodes()[2]["transport"], "lora")
        self.assertFalse(self.edge(2, 1)["online"])
        self.assertEqual(self.edge(2, 1)["relation"], "declared")

    def test_old_and_future_captures_do_not_refresh_origin(self):
        self.now += 400
        self.link(False)
        for age in (5000, -30):
            self.publish(age=age)
            self.assertFalse(self.nodes()[2]["delivery_online"])
            self.assertEqual(net.last_values()["nodes"][0]["ago_s"], 5000)
        self.assertTrue(self.nodes()[1]["mqtt_recent"])

    def test_duplicate_delivery_cannot_keep_origin_alive(self):
        self.link(False)
        self.publish()
        self.now += 200
        self.link(False)
        self.publish(age=200)
        self.assertFalse(self.nodes()[2]["delivery_online"])
        self.assertTrue(self.nodes()[1]["delivery_online"])

    def test_new_origin_seen_only_through_supernode_is_visible(self):
        self.now += 1
        self.link(False)
        self.publish(origin=3)
        node = self.nodes()[3]
        self.assertEqual(node["role"], "node")
        self.assertEqual(node["transport"], "relay")
        self.assertTrue(self.edge(3, 1)["online"])
        sample = net.last_values()["nodes"][0]
        self.assertEqual(sample["via_publisher"], 1)
        self.assertEqual(sample["ago_s"], 0)

    def test_fresh_mqtt_survives_expired_lora_heartbeat(self):
        self.now += 400
        self.link(False)
        self.publish(origin=1)
        self.assertTrue(self.nodes()[1]["mqtt_recent"])
        self.assertTrue(self.edge(1, "cellular")["online"])

    def test_newer_negative_diagnostic_overrides_old_publication(self):
        self.publish(origin=1)
        self.now += 1
        self.buf.nbiot_update(1, 0, 0)
        self.assertFalse(self.nodes()[1]["mqtt_recent"])

    def test_newer_cellular_measurement_replaces_recent_lora_delivery(self):
        self.buf.conn.execute(
            "INSERT INTO buffer (origin_id, ts, seq, t_recv, reads_json) VALUES (?, ?, ?, ?, ?)",
            (2, self.now - 1000, 1, self.now, "[10]"))
        self.buf.conn.commit()
        self.publish()
        sample = net.last_values()["nodes"][0]
        self.assertTrue(sample["via_nbiot"])
        self.assertEqual(sample["channels"][0]["value"], 24.5)
        self.assertEqual(sample["ago_s"], 0)

    def test_late_or_future_lora_capture_does_not_replace_the_latest_value(self):
        self.buf.conn.executemany(
            "INSERT INTO buffer (origin_id, ts, seq, t_recv, reads_json) VALUES (2, ?, ?, ?, ?)",
            [(self.now - 5, 2, self.now - 4, '[22]'),
             (self.now - 10, 1, self.now - 3, '[21]'),
             (self.now + 3600, 3, self.now - 2, '[99]')])
        self.buf.conn.commit()
        sample = net.last_values()['nodes'][0]
        self.assertEqual((sample['captured_ts'], sample['channels'][0]['value']), (self.now - 5, 22))

    def test_failed_lora_read_keeps_the_latest_good_value_by_capture_time(self):
        self.buf.conn.executemany(
            "INSERT INTO buffer (origin_id, ts, seq, t_recv, reads_json) VALUES (2, ?, ?, ?, ?)",
            [(self.now - 15, 2, self.now - 14, '[22]'),
             (self.now - 5, 3, self.now - 4, '{"v":[null],"st":[2]}'),
             (self.now - 20, 1, self.now - 3, '[21]')])
        self.buf.conn.commit()
        sample = net.last_values()['nodes'][0]
        channel = sample['channels'][0]
        self.assertEqual((sample['captured_ts'], channel['st_code'], channel['value'], channel['value_ago_s']),
                         (self.now - 5, 2, 22, 15))

    def test_large_buffer_uses_capture_for_latest_and_receipt_for_window(self):
        self.now = 1800000000
        uid, retired = "111111111111", "222222222222"
        tag = "abcd1234"

        def payload(value, device=uid, catalog=tag):
            return json.dumps(dict(v=[value], device_uid=device, catalog_tag=catalog))

        insert = """INSERT INTO buffer(origin_id,device_uid,boot_id,ts,seq,t_recv,reads_json,published)
                    VALUES(1,?,?,?,?,?,?,?)"""
        now = self.now
        with self.buf.conn as db:
            self.assertTrue(identity.observe(db, 1, uid, 2))
            db.execute("INSERT INTO identity_catalogs(uid,tag,origin,catalog_json) VALUES(?,?,1,?)",
                       (uid, tag, '{"reads":[{"id":"temperature","unit":"C"}]}'))
            old = payload(0)
            db.executemany(insert, ((uid, 1, now - 4000 - i, i, now - 4000 - i, old, 1)
                                    for i in range(31993)))
            db.executemany(insert, [
                (uid, 1, now - 10, 1, now - 10, payload(11), 1),
                (uid, 2, now - 10, 2, now - 9, payload(12), 1),
                (uid, 2, now - 10, 3, now - 8, payload(None), 0),
                (uid, 2, now - 8000, 4, now - 7, payload(13), 0),
                (retired, 3, now - 5, 5, now - 5, payload(14, retired), 1),
                (uid, 2, now + 60, 6, now - 4, payload(15), 1),
                (uid, 2, now - 11, 7, now - 3, payload(16, catalog="ffffffff"), 1),
            ])
        # Se acota el trabajo de SQLite sin depender de la velocidad del equipo.
        with patch.object(net, '_conn', return_value=db):
            db.set_progress_handler(lambda: 1, 100000)
            try:
                sample, = net.last_values(window_s=10, include_cloud=False)['nodes']
            finally:
                db.set_progress_handler(None, 0)
        channel, = sample['channels']
        self.assertEqual((sample['captured_ts'], channel['value'], channel['value_ago_s']), (now - 10, 12, 10))
        self.assertEqual(channel['serie'], [[now - 10, 11], [now - 9, 12], [now - 8, None], [now - 7, 13]])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM buffer").fetchone()[0], 32000)

    def test_slow_sampling_uses_its_own_deadline(self):
        self.link(False)
        with patch.object(net, "_observed_sample_period_s", return_value=600):
            self.publish(age=300)
            self.assertTrue(self.nodes()[2]["delivery_online"])
            self.now += 181
            self.link(False)
            self.assertTrue(self.nodes()[2]["delivery_online"])
            self.now += 800
            self.link(False)
            self.assertFalse(self.nodes()[2]["delivery_online"])

    def test_heartbeat_has_135_seconds_even_without_history(self):
        for elapsed, expected in ((31, True), (134, True), (135, False)):
            self.now = 10000 + elapsed
            self.link(True)
            self.assertEqual(self.nodes()[2]["lora_route_online"], expected)

    def test_cellular_captures_learn_cadence_and_ignore_duplicates(self):
        self.now += 2000
        self.link(False)
        for age in (1200, 600, 0):
            self.publish(age=age)
        n = self.nodes()[2]
        self.assertEqual(n["sample_period_s"], 600)
        self.assertEqual(n["datos_s"], 1215)
        self.now += 200
        self.link(False)
        self.publish(age=200)
        self.assertEqual(self.nodes()[2]["sample_period_s"], 600)
        self.assertEqual(self.nodes()[2]["delivery_ago_s"], 200)
        self.assertTrue(self.nodes()[2]["delivery_online"])
        count = self.buf.conn.execute("SELECT COUNT(*) FROM nbiot_captures").fetchone()[0]
        self.assertEqual(count, 3)

    def test_cadence_history_is_bounded_and_future_sample_is_ignored(self):
        for _ in range(12):
            self.now += 5
            self.publish()
        self.publish(age=-100)
        self.link(False)
        n = self.nodes()[2]
        self.assertEqual(n["sample_period_s"], 5)
        self.assertEqual(n["datos_s"], 45)
        self.assertEqual(n["capture_at"], self.now)
        self.assertEqual(self.buf.conn.execute("SELECT COUNT(*) FROM nbiot_captures").fetchone()[0], 8)

    def test_broker_loss_is_not_a_modem_failure_and_keeps_values(self):
        self.now += 1
        self.link(False)
        self.publish()
        self.buf.status_heartbeat(False, True, False)
        nodes = self.nodes()
        self.assertFalse(nodes[2]["delivery_online"])
        self.assertFalse(nodes[2]["cellular_observable"])
        self.assertEqual(nodes[1]["mqtt_state"], "unknown")
        self.assertEqual(net.last_values()["nodes"][0]["channels"][0]["value"], 24.5)
        self.assertFalse(self.edge(2, 1)["online"])

    def test_negative_modem_invalidates_topology_and_later_publication_restores_it(self):
        self.now += 1
        self.publish()
        self.now += 1
        self.buf.nbiot_update(1, 0, 0)
        self.buf.status_update(1, "BEACON", parent_id=3)
        nodes = self.nodes()
        self.assertEqual(nodes[1]["mqtt_state"], "down")
        self.assertFalse(nodes[2]["delivery_online"])
        self.now += 1
        self.publish()
        self.assertTrue(self.nodes()[2]["delivery_online"])
        self.assertEqual(self.nodes()[1]["mqtt_state"], "up")

    def test_network_reads_share_one_snapshot_and_measure_each_period_once(self):
        for read in (net.network_state, net.snapshot):
            with self.subTest(read=read.__name__), \
                    patch.object(net, "gateway_connect", wraps=net.gateway_connect) as connect, \
                    patch.object(net, "_observed_sample_period_s", wraps=net._observed_sample_period_s) as period:
                result = read()
                state = result.get("state", result)
                self.assertIn("generated_at", state)
                self.assertIn("route_options", state["nodes"][0])
                self.assertCountEqual([c.args[1] for c in period.call_args_list], [1, 2])
                connect.assert_called_once()
                self.assertIsNone(net._READ_CONN.get())

    def test_network_snapshot_is_consistent_and_released_after_failure(self):
        read_link = net.gateway_link_state

        def change_link():
            self.link(False)
            return read_link()

        with patch.object(net, "gateway_link_state", side_effect=change_link):
            self.assertTrue(net.network_state()["lora_link"])
        self.assertFalse(net.network_state()["lora_link"])
        with patch.object(net, "gateway_link_state", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            net.network_state()
        self.assertIsNone(net._READ_CONN.get())
        self.link(True)
        self.assertTrue(net.network_state()["lora_link"])

    def test_snapshot_matches_fresh_api_across_cellular_expiry(self):
        self.now += 1
        self.link(False)
        self.publish()
        with patch.object(net, "HEARTBEAT_S", 1000):
            snapshot = net.snapshot()["state"]
            for elapsed in (0, 14, 44, 45, 134, 135):
                self.now = 10001 + elapsed
                projected = net.project_state(deepcopy(snapshot), self.now)["nodes"]
                expected = self.nodes()
                for node in projected:
                    for key in ("transport", "delivery_online", "lora_route_online", "mqtt_state", "nbiot_state"):
                        self.assertEqual(node[key], expected[node["origin"]][key], (elapsed, node["origin"], key))

    def test_actual_paths_replace_inferred_tree_and_expire_without_refresh(self):
        self.buf.observe_route(2, self.now, 7, "lora", 255, [2, 3, 255], self.now, self.now)
        graph = net.topology()
        edges = {(e["from"], e["to"]):e for e in graph["edges"]}
        self.assertNotIn((2, 1), edges)
        self.assertTrue(edges[(2, 3)]["online"])
        self.assertEqual(edges[(3, 255)]["relation"], "observed")
        self.link(False)
        self.publish()
        self.buf.observe_route(2, self.now, 8, "nbiot", 1, [2, 3, 1], self.now, self.now)
        graph = net.topology()
        edges = {(e["from"], e["to"]):e for e in graph["edges"]}
        self.assertEqual(edges[(2, 3)]["transport"], "relay")
        self.assertTrue(edges[(3, 1)]["online"])
        self.assertNotIn((3, 255), edges)
        self.assertNotIn((2, 1), edges)
        self.now += 1000
        self.link(False)
        self.assertFalse(self.edge(3, 1)["online"])

    def test_new_sample_replaces_old_route_and_disconnect_keeps_only_last(self):
        self.publish()
        self.buf.observe_route(2, self.now, 8, "nbiot", 1, [2, 1], self.now, self.now)
        self.now += 1
        self.link(True)
        self.buf.observe_route(2, self.now, 9, "lora", 255, [2, 255], self.now, self.now)
        for disconnected in (False, True):
            if disconnected:
                self.link(False)
            state = net.network_state()
            graph = net.topology(state)
            edges = {(e["from"], e["to"]): e for e in graph["edges"]}
            self.assertNotIn((2, 1), edges)
            self.assertEqual(edges[(2, 255)]["online"], not disconnected)
            node = next(n for n in state["nodes"] if n["origin"] == 2)
            self.assertEqual(node["delivery_online"], not disconnected)

    def test_backlog_does_not_replace_current_lora_sample(self):
        self.buf.observe_route(2, self.now, 10, "lora", 255, [2, 255], self.now, self.now)
        self.now += 1
        self.publish(age=30)
        self.buf.observe_route(2, self.now-30, 9, "nbiot", 1, [2, 1], self.now, self.now)
        self.assertEqual(self.nodes()[2]["transport"], "lora")
        self.assertFalse(any(e["from"] == 2 and e["to"] == 1 for e in net.topology()["edges"]))

    def test_latest_sample_on_both_routes_then_one_route_then_silence(self):
        self.publish()
        self.buf.observe_route(2, self.now, 10, "lora", 255, [2, 255], self.now, self.now)
        self.buf.observe_route(2, self.now, 10, "nbiot", 1, [2, 1], self.now, self.now)
        self.assertTrue(self.edge(2, 255)["online"])
        self.assertTrue(self.edge(2, 1)["online"])
        self.now += 1
        self.buf.observe_route(2, self.now, 11, "nbiot", 1, [2, 1], self.now, self.now)
        self.assertEqual(self.nodes()[2]["transport"], "relay")
        self.assertFalse(any(e["from"] == 2 and e["to"] == 255 for e in net.topology()["edges"]))
        self.now += 400
        self.link(False)
        self.assertFalse(self.edge(2, 1)["online"])
        self.assertFalse(any(e["from"] == 2 and e["to"] == 255 for e in net.topology()["edges"]))

    def test_same_sample_routes_expire_without_resurrecting_history(self):
        self.publish()
        self.buf.observe_route(2, self.now, 65535, "lora", 255, [2,255], self.now, self.now)
        self.buf.observe_route(2, self.now, 65535, "nbiot", 1, [2,1], self.now, self.now)
        snapshot = net.snapshot()["state"]
        for elapsed, connected in ((0, True), (46, True), (200, True), (0, False)):
            state = deepcopy(snapshot)
            state["generated_at"] += elapsed
            state["observation_lost"] = not connected
            net.project_state(state, state["generated_at"] if connected else 1e15)
            origin_edges = [e for e in net.topology(state)["edges"] if e["from"] == 2]
            self.assertEqual(len(origin_edges), 2 if elapsed == 0 and connected else 1)

    def test_heard_traffic_does_not_refresh_old_parent(self):
        self.now += 140
        self.link(True)
        self.buf.status_update(1, "HEARTBEAT")
        self.buf.status_update(2, "HEARTBEAT")
        self.assertFalse(self.nodes()[2]["lora_route_online"])

    def test_unknown_parent_and_cycles_do_not_confirm_gateway_route(self):
        for parent in (3, 2):
            self.buf.status_update(1, "BEACON", parent_id=parent)
            self.assertFalse(self.nodes()[2]["lora_route_online"])


if __name__ == "__main__":
    unittest.main()
