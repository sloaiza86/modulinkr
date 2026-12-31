"""Comprueba el reenvío de catálogo hacia la raíz con UART simulada."""
import unittest
from unittest.mock import patch

import test_tx_ack_timing as timing


CASES = r'''
 using namespace protocol;
 using Status = LoraP2P::Status;
 lora.sf_=12; lora.sec_enabled_=true; lora.setRootBeaconRelay(true);
 auto& w=lora.direct_register_window_;
 w.observe(9,1,100);w.observe(9,2,30100);
 auto part=frame(0,kAddrGateway,2,kFrameNodeRegister);
 part[kOffHopSrc]=1;part.resize(242);
 auto heartbeat=frame(10,kAddrGateway,1,kFrameHeartbeat);heartbeat[kOffHopSrc]=1;
 auto raw=frame(11,kAddrGateway,1,kFrameModbusRawReady);raw[kOffHopSrc]=1;
 auto welcome=frame(12,2,kAddrGateway,kFrameWelcome);welcome[kOffHopSrc]=1;
 auto echo=frame(13,kAddrBroadcast,kAddrGateway,kFrameBeacon);echo[kOffHopSrc]=1;echo.resize(kSecOverhead+7);
 auto ack=frame(14,2,kAddrGateway,kFrameAck);ack[kOffHopSrc]=1;
 LoraP2P::RxFrame received{};received.frame_type=kFrameNodeRegister;received.origin_id=2;
 received.dest_id=kAddrGateway;received.hop_src=2;received.hop_dst=1;received.ttl=10;
 received.payload_length=184;received.payload[0]=1;received.payload[1]=6;
 auto submitPart=[&]{return lora.sendRelayRegister(received,part.data(),part.size());};
 auto put=[&](const std::vector<uint8_t>& f){return lora.sendRaw(f.data(),f.size());};
 auto kind=[&](uint8_t type){return lora.tx_in_flight_ && lora.last_tx_[kOffFrameType]==type;};
 auto last=[&](uint8_t type){assert(kind(type));};
 if(name=="part_two" || name=="part_four" || name=="clear_frame" || name=="absent_root"){
     if(name=="clear_frame"){lora.sec_enabled_=false;part.resize(part.size()-kSecEnvelope);}
     const uint32_t lead=name=="part_four"?3790:3580;
     clock_ms=60100-lora.airtimeMs((lora.sec_enabled_?kSecOverhead:kOverhead)+7)-lead;
     assert(lora.airtimeMs(part.size())>lead);
     assert(submitPart()==Status::OK && uart.writes.empty() && lora.txQueued()==1);
     for(uint32_t t: {60000u,60900u,63700u,67000u}){advance(t);assert(uart.writes.empty());}
     if(name!="absent_root"){clock_ms=67200;w.observe(9,3,clock_ms);advance(clock_ms);}
     else {advance(90099);assert(uart.writes.empty());advance(90100);}
     last(kFrameNodeRegister);assert(lora.last_tx_len_==part.size() && uart.writes.size()==1);
     done(clock_ms+8692);
     assert(!lora.txQueued() && !lora.tx_in_flight_ && lora.relayListenActive(clock_ms+8692));
     advance(clock_ms+19500);assert(uart.writes.size()==1);
 }else if(name=="fits_real_length"){
     clock_ms=50500;part.resize(80);
     assert(submitPart()==Status::OK);last(kFrameNodeRegister);
 }else if(name=="priorities"){
     clock_ms=56520;
     lora.holdQueue(800);
     assert(submitPart()==Status::OK);
     for(unsigned i=0;i<3;i++) assert(put(heartbeat)==Status::OK);
     assert(put(welcome)==Status::OK && put(echo)==Status::OK);
     assert(lora.txQueued()==6);
     advance(57320);last(kFrameWelcome);done(59500);
     assert(!lora.tx_in_flight_ && lora.txQueued()==5);
     clock_ms=61500;w.observe(9,3,clock_ms);advance(clock_ms);
     last(kFrameNodeRegister);assert(lora.txQueued()==4);
     done(70192);assert(!lora.tx_in_flight_);
     advance(88771);assert(!lora.tx_in_flight_);
     advance(88772);assert(!kind(kFrameBeacon) && !lora.relay_echo_len_);
 }else if(name=="raw_and_ack_guards"){
     clock_ms=56520;assert(submitPart()==Status::OK);
     assert(lora.canSendRawReady() && lora.modbusWindow(clock_ms));
     assert(put(raw)==Status::OK);last(kFrameModbusRawReady);
     done(60000);assert(lora.rawReceiveTurn(clock_ms));
     w.observe(9,3,60500);advance(60500);assert(!lora.tx_in_flight_);
     lora.ack_guard_active_=true;lora.ack_guard_started_ms_=60500;lora.ack_guard_duration_ms_=4000;
     advance(64000);assert(!lora.tx_in_flight_);
     advance(64500);last(kFrameNodeRegister);
 }else if(name=="cad_yields"){
     clock_ms=43000;assert(submitPart()==Status::OK);last(kFrameNodeRegister);
     clock_ms=47700;uart.feed("AT_BUSY_ERROR");lora.poll();
     assert(!lora.tx_in_flight_ && lora.txQueued()==1);
     assert(put(ack)==Status::OK);last(kFrameAck);done(50700);
     advance(56392);assert(!lora.tx_in_flight_ && uart.writes.size()==2);
     assert(put(echo)==Status::OK && lora.txQueued()==2);
     advance(64000);assert(!lora.tx_in_flight_);
     w.observe(9,3,65000);advance(65000);last(kFrameNodeRegister);
     assert(lora.busy_tries_==1 && uart.writes.size()==3 && !lora.txTimeouts());
     done(73692);assert(uart.writes.size()==3 && !kind(kFrameBeacon));
 }else if(name=="cad_limit"){
     clock_ms=33000;assert(submitPart()==Status::OK);last(kFrameNodeRegister);
     for(unsigned i=1;i<=3;++i){
         uart.feed("AT_BUSY_ERROR");lora.poll();
         assert(!lora.tx_in_flight_ && lora.txQueued()==1);
         const auto at=lora.relay_register_.retry_at;
         w.observe(9,2+i,at);advance(at);last(kFrameNodeRegister);
         assert(lora.busy_tries_==i);
     }
     uart.feed("AT_BUSY_ERROR");lora.poll();assert(!lora.tx_in_flight_ && !lora.txQueued());
     assert(uart.writes.size()==4 && lora.txErrors()==1 && !lora.txTimeouts());
 }else if(name=="reject_and_release"){
     clock_ms=56520;received.payload[0]=6;assert(submitPart()==Status::INVALID_ARGS);
     received.payload[0]=1;received.hop_dst=3;assert(submitPart()==Status::INVALID_ARGS);
     received.hop_dst=1;assert(submitPart()==Status::OK);
     part[0]=99;received.payload[0]=2;assert(submitPart()==Status::TX_FAILED);
     assert(lora.relay_register_.frame[0]!=99 && lora.txQueued()==1);
     lora.setRootBeaconRelay(false);advance(60100);assert(!lora.txQueued() && uart.writes.empty());
     lora.setRootBeaconRelay(true);assert(submitPart()==Status::OK && lora.txQueued()==1);
     lora.setFirmwareOnly(true);advance(60200);assert(!lora.txQueued() && uart.writes.empty());
 }else if(name=="lost_done"){
     clock_ms=33000;assert(submitPart()==Status::OK);last(kFrameNodeRegister);
     advance(33000+lora.in_flight_guard_ms_);assert(!lora.tx_in_flight_ && !lora.txQueued());
     assert(lora.txTimeouts()==1 && lora.tx_uncertain_ && uart.writes.size()==1);
     done(60000);assert(!lora.txDone());
 }else assert(false);
}
'''


class ForwardedRegisterWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver = (timing.SRC / 'lora.cpp').read_text()
        airtime = timing.function(driver, 'uint32_t LoraP2P::airtimeMs(size_t len_bytes) const')
        harness = timing.HARNESS.replace('uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}',
                                         'constexpr uint16_t kPreambleSymbols=8;\n' + airtime)
        cases = timing.CASES.split(' if(name=="firmware_only_queue"')[0] + CASES
        with patch.object(timing, 'HARNESS', harness), patch.object(timing, 'CASES', cases):
            timing.TxAckTimingTests.setUpClass.__func__(cls)

    def test_forward_without_crossing_root_beacon(self):
        for case in ('part_two', 'part_four', 'clear_frame', 'absent_root', 'fits_real_length', 'priorities', 'raw_and_ack_guards',
                     'cad_yields', 'cad_limit', 'reject_and_release', 'lost_done'):
            with self.subTest(case=case):
                timing.TxAckTimingTests.check_case(self, case)
