"""Comprueba la recepción de una muestra durante la escucha de catálogo del relé."""
import unittest
from unittest.mock import patch

import test_register_relay_timing as radio
import test_tx_ack_timing as native


CASES = r'''
 lora.sf_=12;lora.sec_enabled_=true;
 lora.setGatewayHopsCallback([](uint8_t dest){return uint8_t(dest==255 ? 1 : 0);});
 auto invite=frame(4,0,255,protocol::kFrameBeacon);
 invite[protocol::kOffHopSrc]=1;invite[protocol::kOffHopDst]=0;
 lora.sendRaw(invite.data(),invite.size());done(100);
 assert(lora.relayListenActive(101));
 auto queued=[&](uint8_t seq){
  auto local=frame(seq,255,1,protocol::kFrameHeartbeat);local[protocol::kOffHopSrc]=1;
  assert(lora.sendRaw(local.data(),local.size())==LoraP2P::Status::OK);
 };
 for(uint8_t i=0;i<4;++i)queued(40+i);
 auto wire=frame(71,255,2);wire.resize(92,0);
 wire[protocol::kOffHopSrc]=1;
 LoraP2P::RxFrame child{};
 child.hop_dst=1;child.hop_src=2;child.origin_id=2;child.dest_id=255;child.frame_type=protocol::kFrameTelemetryRoute;
 auto sample=[&](uint32_t ts){return lora.sendRelaySample(child,wire.data(),wire.size(),ts);};
 auto flight=[&](){return lora.last_tx_[protocol::kOffSeqLow];};
 auto reply=ack(71,1221,255,17);reply.dest_id=2;memset(reply.dest_uid,2,6);
 auto ackwire=frame(92,2,255,protocol::kFrameAck);ackwire[protocol::kOffHopSrc]=1;
 if(name=="unrelated" || name=="no_parent"){
  if(name=="unrelated")child.frame_type=protocol::kFrameModbusRaw;
  else wire[protocol::kOffHopDst]=3;
  assert(sample(1221)==LoraP2P::Status::TX_FAILED);
  assert(!lora.relay_sample_.len && lora.txQueued()==4 && uart.writes.size()==1);return 0;
 }
 bool protected_turn=name!="immediate" && name!="cad";
 if(protected_turn){lora.holdQueue(1000);}
 if(name=="old_ack"){
  lora.ack_guard_active_=true;lora.ack_guard_started_ms_=100;lora.ack_guard_duration_ms_=1600;
 }
 assert(sample(1221)==LoraP2P::Status::OK);
 if(protected_turn){
  assert(lora.txQueued()==5 && lora.relay_sample_.len && uart.writes.size()==1);
  assert(sample(1221)==LoraP2P::Status::OK && lora.txQueued()==5);
  if(name=="new_sample_full"){
   assert(sample(1222)==LoraP2P::Status::TX_FAILED && lora.txQueued()==5);
  }else if(name=="reset"){
   lora.discardTxQueue();advance(30000);assert(lora.txQueued()==0 && uart.writes.size()==1);
   return 0;
  }else if(name=="maintenance" || name=="lost_parent"){
   if(name=="maintenance")lora.setFirmwareOnly(true);
   else lora.setGatewayHopsCallback([](uint8_t){return uint8_t(0);});
   advance(1100);assert(!lora.relay_sample_.len && lora.txQueued()==4 && uart.writes.size()==1);return 0;
  }else if(name=="ack_first"){
   memcpy(lora.relay_ack_,ackwire.data(),ackwire.size());lora.relay_ack_len_=ackwire.size();
   advance(1100);assert(flight()==92 && lora.txQueued()==5 && uart.writes.size()==2);done(1150);
  }else if(name=="old_ack"){
   advance(1100);assert(!lora.tx_in_flight_ && lora.txQueued()==5);
   advance(1700);
  }
  if(name!="old_ack" && name!="ack_first")advance(1100);
 }
 assert(flight()==71 && lora.txQueued()==4 && lora.relayListenActive(clock_ms));
 assert(sample(1221)==LoraP2P::Status::OK && lora.txQueued()==4);
 if(name=="cad"){
  uart.feed("AT_BUSY_ERROR");lora.poll();
  auto next=lora.busy_at_ms_;lora.holdQueue(next-clock_ms+100);advance(next);
  assert(uart.writes.size()==2);advance(next+100);assert(uart.writes.size()==3 && flight()==71);
 }
 done(2300);assert(lora.ackGuardRemaining(2300));
 assert(sample(1221)==LoraP2P::Status::OK && lora.txQueued()==4);
 assert(lora.sendRelayAck(reply,ackwire.data(),ackwire.size())==LoraP2P::Status::OK);
 assert(flight()==92 && !lora.ackGuardRemaining(2300));done(3200);
 assert(lora.txQueued()==4 && lora.relayListenActive(3200) && !lora.tx_in_flight_);
 advance(100+10491);assert(!lora.tx_in_flight_);
 advance(100+10492);assert(flight()==40 && lora.txQueued()==3);
 for(int i=1;i<4;++i){done(11000+i);assert(flight()==40+i);}
 done(11200);assert(lora.txQueued()==0 && !lora.tx_in_flight_);
}
'''


class RelaySampleTurnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(radio,'CASES',CASES):
            radio.RegisterRelayTimingTests.setUpClass.__func__(cls)

    def test_relay_sample(self):
        for scenario in ('immediate','raw_hold','old_ack','ack_first','cad','reset','maintenance','lost_parent','unrelated','no_parent','new_sample_full'):
            with self.subTest(scenario=scenario):
                native.TxAckTimingTests.check_case(self,scenario)
