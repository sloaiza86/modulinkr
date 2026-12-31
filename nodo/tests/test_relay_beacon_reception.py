"""Ejecuta el arbitraje del relé con la UART simulada y los tiempos de aire del firmware."""
import unittest
from unittest.mock import patch

import test_tx_ack_timing as timing


CASES = r'''
 using namespace protocol;
 using Status = LoraP2P::Status;
 lora.sf_=12; lora.bw_khz_=125; lora.cr_index_=0; lora.sec_enabled_=true;
 lora.setRootBeaconRelay(true);
 auto& window=lora.direct_register_window_;
 window.observe(9,1,100);
 auto make=[&](unsigned seq, uint8_t type, uint8_t dest=kAddrGateway, uint8_t origin=1) {
     auto f=frame(seq,dest,origin,type); f[kOffHopSrc]=1;
     if(type==kFrameBeacon) f.resize(kSecOverhead+7);
     else if(type==kFrameModbusDebug) f.resize(110);
     return f;
 };
 auto put=[&](const std::vector<uint8_t>& f) {return lora.sendRaw(f.data(),f.size());};
 auto inflight=[&](unsigned seq) {
     return lora.tx_in_flight_ && (unsigned(lora.last_tx_[kOffSeqLow]) |
            (unsigned(lora.last_tx_[kOffSeqHigh])<<8))==seq;
 };
 auto heartbeat=make(10,kFrameHeartbeat);
 auto debug=make(11,kFrameModbusDebug);
 auto telemetry=make(12,kFrameTelemetryRoute);
 auto raw=make(21,kFrameModbusRawReady);
 auto alarm=make(22,kFrameNodeHealth);
 auto echo=make(31,kFrameBeacon,kAddrBroadcast,kAddrGateway);
 auto newer=make(32,kFrameBeacon,kAddrBroadcast,kAddrGateway);
 if(name=="bounded"){
     assert(window.receiveOpportunity(29500,2500,2794,2958));
     assert(!window.receiveOpportunity(13000,2500,2794,2958));
     window.observe(9,2,30100);
     for(unsigned round=1;round<8;round++){
         const uint32_t due=30100+round*30000;
         assert(window.receiveOpportunity(due-3000,2900,2794,2958));
         assert(window.receiveOpportunity(due+3100,2900,2794,2958));
         assert(!window.receiveOpportunity(due+5000,2900,2794,2958));
         assert(!window.receiveOpportunity(due+12000,2900,2794,2958));
     }
     DirectRegisterWindow alternate;
     uint32_t base=0xffffc000;
     alternate.observe(9,1,base); alternate.observe(9,2,base+45000);
     assert(alternate.receiveOpportunity(base+91000,3000,2794,2958));
     assert(!alternate.receiveOpportunity(base+110000,3000,2794,2958));
     assert(!alternate.receiveOpportunity(base+110000,45000,2794,2958));
 }else if(name=="normal_and_scope"){
     window.observe(9,2,30100);clock_ms=58500;
     assert(put(debug)==Status::OK && put(heartbeat)==Status::OK && put(telemetry)==Status::OK);
     assert(!lora.tx_in_flight_ && lora.txQueued()==3);
     assert(put(alarm)==Status::OK && inflight(22));done(60100);
     assert(!lora.tx_in_flight_);
     advance(62800);assert(!lora.tx_in_flight_);
     advance(65000);assert(inflight(11));
     done(67000);assert(inflight(10));
     done(69000);assert(inflight(12));
 }else if(name=="urgent"){
     window.observe(9,2,30100);clock_ms=58500;lora.holdQueue(500);
     assert(put(debug)==Status::OK && put(heartbeat)==Status::OK && put(raw)==Status::OK);
     assert(!lora.tx_in_flight_);
     advance(59100);assert(inflight(21) && lora.txQueued()==2);
     done(61000);assert(!lora.tx_in_flight_ && lora.queueHeld());
     advance(61000+kRawListenMs+50);assert(!lora.tx_in_flight_);
     advance(65000);assert(inflight(11));
 }else if(name=="admission"){
     clock_ms=30100;window.observe(9,2,clock_ms);lora.holdQueue(700);
     for(unsigned i=0;i<4;i++)assert(put(debug)==Status::OK);
     assert(put(echo)==Status::OK && put(newer)==Status::OK && lora.txQueued()==5);
     assert(!diag::has("mesh.beacon_echo_tx_done"));
     advance(30800);assert(inflight(32) && lora.txQueued()==4);
     done(33300);assert(diag::has("mesh.beacon_echo_tx_done seq=32"));
     assert(!lora.tx_in_flight_ && lora.relayListenActive(42000));
     advance(44400);assert(inflight(11));
 }else if(name=="expired"){
     clock_ms=30100;window.observe(9,2,clock_ms);lora.holdQueue(18000);
     assert(put(echo)==Status::OK && put(heartbeat)==Status::OK);
     advance(48200);assert(inflight(10) && diag::has("mesh.beacon_echo_expired"));
     assert(!diag::has("mesh.beacon_echo_tx_done") && lora.txDropped()==1);
 }else if(name=="long_register_guard"){
     clock_ms=22400;
     lora.relay_listen_start_ms_=clock_ms; lora.relay_listen_ms_=18580;
     clock_ms=30100;window.observe(9,2,clock_ms);
     assert(put(echo)==Status::OK && !lora.tx_in_flight_);
     advance(40979); assert(!lora.tx_in_flight_ && lora.txQueued()==1);
     advance(40980); assert(inflight(31) && !diag::has("mesh.beacon_echo_expired"));
 }else if(name=="cad_first_retry"){
     clock_ms=30100;window.observe(9,2,clock_ms);assert(put(echo)==Status::OK);
     uart.feed("AT_BUSY_ERROR");lora.poll();
     assert(lora.busy_retry_pending_ && uart.writes.size()==1);
     advance(43138);assert(inflight(31) && lora.busy_tries_==1 && uart.writes.size()==2);
     uart.feed("AT_BUSY_ERROR");lora.poll();
     advance(45000);assert(!lora.tx_in_flight_ && uart.writes.size()==2 &&
         !diag::has("mesh.beacon_echo_tx_done") && !lora.txTimeouts());
 }else if(name=="cad_expire" || name=="cad_replace"){
     clock_ms=30100;window.observe(9,2,clock_ms);assert(put(echo)==Status::OK);
     uart.feed("AT_BUSY_ERROR");lora.poll();assert(lora.busy_retry_pending_);
     if(name=="cad_replace"){
         clock_ms+=900;assert(put(newer)==Status::OK);lora.poll();
         assert(inflight(32) && uart.writes.size()==2 && !lora.busy_retry_pending_);
     }else{
         advance(45000);assert(!lora.tx_in_flight_ && uart.writes.size()==1);
     }
     assert(!lora.txTimeouts() && !lora.tx_uncertain_ && !lora.mute_flagged_ && !lora.txDone());
 }else if(name=="busy_routine"){
     window.observe(9,2,30100);clock_ms=42000;assert(put(heartbeat)==Status::OK);
     clock_ms=58500;uart.feed("AT_BUSY_ERROR");lora.poll();advance(59100);
     assert(lora.busy_retry_pending_ && uart.writes.size()==1 && !lora.txTimeouts());
     advance(62700);assert(lora.busy_retry_pending_);
     advance(64900);assert(uart.writes.size()==2 && !lora.busy_retry_pending_ && !lora.txTimeouts());
 }else if(name.rfind("ordered_",0)==0){
     lora.setRootBeaconRelay(false);
     static uint16_t latest=31;
     static uint32_t root_boot=17;
     lora.setEchoCheck([](const uint8_t* uid,uint32_t boot,uint16_t seq,uint32_t){
         return uid[0]==255 && boot==root_boot && seq==latest;
     });
     clock_ms=100;
     if(name=="ordered_fifo"){
         lora.holdQueue(500);lora.txq_head_=3;
         assert(put(heartbeat)==Status::OK && put(echo)==Status::OK);
         assert(put(alarm)==Status::OK && put(debug)==Status::OK && lora.txQueued()==4);
         latest=32;
         assert(put(newer)==Status::OK && lora.txQueued()==4 && lora.txDropped()==1);
         advance(600);assert(inflight(10));done(800);assert(inflight(22));
         done(1000);assert(inflight(11));done(1200);assert(inflight(32));
         assert(uart.writes.size()==4);
     }else if(name=="ordered_busy"){
         uart.auto_control=false;
         assert(put(echo)==Status::OK);uart.feed("AT_BUSY_ERROR");lora.poll();
         assert(lora.busy_retry_pending_ && uart.controls.size()==1);
         latest=32;assert(put(raw)==Status::OK);lora.poll();
         assert(!lora.tx_in_flight_ && uart.writes.size()==1);
         uart.feed("OK");lora.poll();assert(uart.controls.size()==2 && uart.writes.size()==1);
         uart.feed("OK");lora.poll();assert(inflight(21) && uart.writes.size()==2 && lora.txDropped()==1);
     }else if(name=="ordered_retries"){
         assert(put(echo)==Status::OK);
         for(unsigned attempt=1;attempt<=3;attempt++){
             uart.feed("AT_BUSY_ERROR");lora.poll();assert(lora.busy_retry_pending_);
             advance(lora.busy_at_ms_);assert(inflight(31) && uart.writes.size()==attempt+1);
         }
         uart.feed("AT_BUSY_ERROR");lora.poll();
         assert(!lora.tx_in_flight_ && uart.writes.size()==4 && uart.controls.size()==8);
     }else if(name=="ordered_rx_retry"){
         assert(put(echo)==Status::OK);
         uart.feed("AT_BUSY_ERROR");lora.poll();
         lora.ring_count_=1;lora.ring_[0].frame_type=kFrameBeacon;
         advance(lora.busy_at_ms_);assert(lora.busy_retry_pending_ && uart.writes.size()==1);
         lora.ring_count_=0;root_boot++;lora.poll();
         assert(!lora.tx_in_flight_ && uart.writes.size()==1);
     }else if(name=="ordered_rx_fifo"){
         lora.holdQueue(500);assert(put(echo)==Status::OK && put(debug)==Status::OK && put(raw)==Status::OK);
         lora.ring_count_=1;lora.ring_[0].frame_type=kFrameBeacon;
         advance(600);assert(inflight(21));
         latest=32;lora.ring_count_=0;done(700);advance(700+kRawListenMs+1);
         assert(inflight(11) && uart.writes.size()==2 && lora.txDropped()==1);
     }else if(name=="ordered_fast"){
         lora.sf_=7;latest=32;
         assert(put(echo)==Status::OK && inflight(31));
         uart.feed("AT_BUSY_ERROR");lora.poll();advance(lora.busy_at_ms_);
         assert(inflight(31) && uart.writes.size()==2);
     }else assert(false);
 }else if(name=="outside"){
     window.observe(9,2,30100);clock_ms=58500;
     lora.sf_=7;assert(put(debug)==Status::OK && inflight(11));done(59000);
     lora.sf_=12;lora.setRootBeaconRelay(false);
     assert(put(heartbeat)==Status::OK && inflight(10));done(60000);
     lora.setRootBeaconRelay(true);lora.holdQueue(400);
     assert(put(echo)==Status::OK && lora.txQueued()==1);
     lora.setRootBeaconRelay(false);advance(61000);
     assert(!lora.tx_in_flight_ && !lora.txQueued());
 }else if(name=="priority"){
     window.observe(9,2,30100);clock_ms=30100;lora.holdQueue(200);
     lora.txq_head_=3;
     assert(put(debug)==Status::OK && put(heartbeat)==Status::OK && put(alarm)==Status::OK && put(echo)==Status::OK);
     advance(30300);assert(inflight(22));
     done(32600);assert(inflight(31));
     done(35200);advance(46100);assert(inflight(11));done(49000);assert(inflight(10));
 }else assert(false);
}
'''


class RelayBeaconReception(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver = (timing.SRC / 'lora.cpp').read_text()
        airtime = timing.function(driver, 'uint32_t LoraP2P::airtimeMs(size_t len_bytes) const')
        harness = timing.HARNESS.replace('uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}',
                                         'constexpr uint16_t kPreambleSymbols=8;\n' + airtime)
        cases = timing.CASES.split(' if(name=="firmware_only_queue"')[0] + CASES
        with patch.object(timing, 'HARNESS', harness), patch.object(timing, 'CASES', cases):
            timing.TxAckTimingTests.setUpClass.__func__(cls)

    def test_relay_beacon_opportunities(self):
        for case in ('bounded', 'normal_and_scope', 'urgent', 'admission', 'expired', 'cad_expire',
                     'long_register_guard','cad_first_retry','cad_replace', 'busy_routine', 'outside', 'priority',
                     'ordered_fifo', 'ordered_busy', 'ordered_retries', 'ordered_rx_retry', 'ordered_rx_fifo', 'ordered_fast'):
            with self.subTest(case=case):
                timing.TxAckTimingTests.check_case(self, case)
