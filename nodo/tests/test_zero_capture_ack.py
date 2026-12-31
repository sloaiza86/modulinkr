"""Verifica el rechazo de una captura sin fecha con radio, colas y persistencia reales."""
import unittest
from unittest.mock import patch

import test_tx_ack_timing as native
from test_route_trace import FS


SCENARIOS = r'''
 const uint16_t seq = 200;
 const uint32_t capture = 700;
 const uint32_t valid_ts = 1710000001;
 const float values[] = {12.5};
 const uint8_t states[] = {2};
 const auto owner = deviceid::own();
 const bool drain = name != "unrelated_drain";
 const uint8_t dest = name == "custody" ? 3 : 255;
 const auto store = [&](const deviceid::Stamp& stamp, uint32_t ts, bool fixed, uint32_t captured_at) {
     assert(outbox.push(1, seq, values, states, 1, captured_at, ts, fixed, nullptr, 0, 0, &stamp));
 };
 outbox.begin(0);

 // La muestra con hora válida comparte UID, sesión y secuencia con la rechazada.
 store(owner, valid_ts, true, capture);
 assert(!outbox.remove(1, seq, owner.boot, 0));
 assert(!outbox.remove(1, seq, 0, valid_ts));
 if(name=="confirmed_save_failure"){
     assert(pending.push(seq,values,states,1,0,255,capture,valid_ts,0,&owner,true));
     g_outbox_inflight=true;
     fail_rename=true;
     handleAck(ack(seq,valid_ts));
     assert(!pending.count() && !g_outbox_inflight && !outbox.storageHealthy());
     assert(diag::has("outbox.removal_failed") && outbox.count()==1 && outbox.oldest()->ts==valid_ts);
     fail_rename=false;
     assert(pending.push(seq,values,states,1,0,255,capture,valid_ts,0,&owner,true));
     g_outbox_inflight=true;
     handleAck(ack(seq,valid_ts));
     assert(!pending.count() && !g_outbox_inflight && outbox.storageHealthy() && !outbox.count());
     return 0;
 }
 assert(pending.push(seq, values, states, 1, 0, 255, capture, valid_ts, 0, &owner));
 assert(pending.push(seq, values, states, 1, 0, dest, capture, 0, 0, &owner, drain));
 const bool exact_copy = name != "absent";
 if (exact_copy) store(owner, 0, true, capture);
 store(owner, 0, false, capture);
 store(owner, 0, true, capture + 1);
 auto other_owner = owner;
 ++other_owner.uid[0];
 store(other_owner, 0, true, capture);
 auto other_boot = owner;
 ++other_boot.boot;
 store(other_boot, 0, true, capture);
 auto other_catalog = owner;
 ++other_catalog.catalog[0];
 store(other_catalog, 0, true, capture);

 const auto count_before = outbox.count();
 const auto saved_before = disk.at("/outbox.bin");
 g_outbox_inflight = true;
 g_led_search_failures = 7;
 const auto queued_frame = frame(seq, dest);
 assert(lora.sendRaw(queued_frame.data(), queued_frame.size(), 0) == LoraP2P::Status::OK);
 auto rejected = ack(seq, 0, dest);
 rejected.payload[2] = protocol::kAckDecodeError;

 handleAck(rejected);
 assert(!diag::has("lora.sample_rejected") && pending.count() == 2 && outbox.count() == count_before);
 done(110);
 const auto guard_before = lora.ackGuardRemaining(clock_ms);
 assert(guard_before > 0);
 for (unsigned i = 0; i < 8; ++i) {
     auto wrong = rejected;
     switch (i) {
         case 0: ++wrong.dest_uid[0]; break;
         case 1: ++wrong.identity.uid[0]; break;
         case 2: memset(wrong.payload + 3, 0, 4); break;
         case 3: ++wrong.payload[3]; break;
         case 4: ++wrong.payload[0]; break;
         case 5: ++wrong.payload[7]; break;
         case 6: wrong.payload[2] = protocol::kAckOk; break;
         case 7: --wrong.payload_length; break;
     }
     handleAck(wrong);
 }
 assert(!diag::has("lora.sample_rejected") && pending.count() == 2 && outbox.count() == count_before);
 assert(disk.at("/outbox.bin") == saved_before && g_outbox_inflight);

 if (name == "custody") {
     handleAck(rejected);
     rejected.origin_id = protocol::kAddrGateway;
     memset(rejected.identity.uid, protocol::kAddrGateway, 6);
     handleAck(rejected);
     assert(!diag::has("lora.sample_rejected") && pending.count() == 2 && outbox.count() == count_before);
     return 0;
 }
 if (name == "short_write" || name == "rename_failure") {
     short_write = name == "short_write";
     fail_rename = name == "rename_failure";
     handleAck(rejected);
     assert(diag::has("lora.rejection_deferred") && !diag::has("lora.sample_rejected"));
     assert(g_outbox_inflight && pending.count() == 2 && outbox.count() == count_before);
     assert(disk.at("/outbox.bin") == saved_before && !outbox.storageHealthy());
     short_write = fail_rename = false;
 }
 handleAck(rejected);
 assert(diag::has("lora.sample_rejected") && !g_lora_acked && g_led_search_failures == 7);
 assert(!g_led_parent && !g_led_custody_target && lora.ackGuardRemaining(clock_ms) == guard_before);
 assert(uart.writes.size() == 1 && g_outbox_inflight == !drain);
 assert(pending.count() == 1 && pending.at(0)->ts == valid_ts);
 assert(outbox.count() == count_before - exact_copy && outbox.storageHealthy());
 handleAck(rejected);
 assert(pending.count() == 1 && outbox.count() == count_before - exact_copy);
 assert(outbox.at(0)->ts == valid_ts);
 const auto first_retained = exact_copy ? 2U : 1U;
 assert(!outbox.at(first_retained)->ts_fixed);
 assert(outbox.at(first_retained + 1)->capture_ms == capture + 1);
 assert(outbox.at(first_retained + 2)->identity.uid[0] == other_owner.uid[0]);
 assert(outbox.at(first_retained + 3)->identity.boot == other_boot.boot);
 assert(outbox.at(first_retained + 4)->identity.catalog[0] == other_catalog.catalog[0]);
 Outbox restored;
 restored.begin(200);
 assert(restored.count() == outbox.count() && restored.at(0)->ts == valid_ts);
}
'''


class ZeroCaptureAckTests(unittest.TestCase):
    flash_fixture = FS.replace('inline bool short_write=false;', 'inline bool short_write=false, fail_rename=false;').replace(
        'disk[b]=disk[a];', 'if (fail_rename) return false; disk[b]=disk[a];')

    @classmethod
    def setUpClass(cls):
        setup = native.CASES.split(' if(name=="firmware_only_queue"', 1)[0]
        with patch.object(native, 'CASES', setup + SCENARIOS):
            native.TxAckTimingTests.setUpClass.__func__(cls)

    def test_ack_after_failed_save_releases_drain_for_identical_retry(self):
        native.TxAckTimingTests.check_case(self, 'confirmed_save_failure')

    def test_rejects_only_the_emitted_capture(self):
        for case in ('draining', 'absent', 'unrelated_drain', 'custody', 'short_write', 'rename_failure'):
            with self.subTest(case=case):
                native.TxAckTimingTests.check_case(self, case)
