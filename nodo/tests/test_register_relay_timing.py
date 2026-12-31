"""Comprueba las esperas de CAD y de escucha del relé con el reloj del Atom simulado."""
import unittest
from unittest.mock import patch

import test_tx_ack_timing as native


CASES = r'''
 if(name=="slow_cad" || name=="slow_cad_wrap"){
  lora.sf_=12;
  auto reg=frame(1,255,1,protocol::kFrameNodeRegister);
  reg[protocol::kOffHopSrc]=1;
  assert(lora.slowRegisterAirtime()==8692);
  clock_ms=name=="slow_cad_wrap" ? 0u-8692u : 0;
  lora.sendRaw(reg.data(),reg.size());fillQueue();
  for(unsigned attempt=0;attempt<3;attempt++){
   uint32_t start=clock_ms;uart.feed("AT_BUSY_ERROR");lora.poll();
   assert(lora.busy_retry_pending_ && lora.busy_at_ms_==start+8692);
   advance(start+8691);assert(uart.writes.size()==attempt+1 && !lora.txTimeouts());
   advance(start+8692);assert(uart.writes.size()==attempt+2 && !lora.busy_retry_pending_ && !lora.txTimeouts());
  }
  uart.feed("AT_BUSY_ERROR");lora.poll();
  assert(lora.busyEvents()==4 && uart.writes.size()==5 && !lora.busy_retry_pending_);
 }else if(name=="cancel_busy_own_register"){
  lora.sf_=12;uart.auto_control=false;
  const uint8_t parent=2;const uint8_t part=2;
  auto frame3=frame(0,255,1,protocol::kFrameNodeRegister);
  frame3[protocol::kOffHopSrc]=1;frame3[protocol::kOffHopDst]=parent;
  clock_ms=281700;
  assert(lora.sendRaw(frame3.data(),frame3.size())==LoraP2P::Status::OK);
  lora.register_tx_fragment_=part;
  assert(!lora.cancelBusyRegister(parent,part));
  uart.feed("AT_BUSY_ERROR");lora.poll();
  assert(lora.busy_retry_pending_ && uart.controls.size()==1);
  assert(!lora.cancelBusyRegister(3,part) && !lora.cancelBusyRegister(parent,1));
  lora.holdQueue(25000);
  assert(lora.cancelBusyRegister(parent,part) && lora.register_tx_fragment_==UINT8_MAX);
  assert(!lora.cancelBusyRegister(parent,part) && !lora.tx_in_flight_);
  uart.feed("+EVT:TXP2P DONE");lora.poll();assert(!lora.txDone() && !lora.txTimeouts());
  auto control=frame(33,255,1,protocol::kFrameHeartbeat);
  assert(lora.sendRaw(control.data(),control.size())==LoraP2P::Status::OK);
  uart.feed("OK");lora.poll();uart.feed("OK");lora.poll();
  assert(uart.controls.size()==2 && uart.writes.size()==1);
  advance(300000);assert(uart.writes.size()==1 && !lora.tx_uncertain_);
  advance(306700);assert(uart.writes.size()==2 && lora.last_tx_[protocol::kOffFrameType]==protocol::kFrameHeartbeat);
 }else if(name=="echo_turn" || name=="forward_turn" || name=="sf7_turn" || name=="overlap" || name=="welcome_return" || name=="hold_rejected"){
  lora.sf_=name=="sf7_turn" ? 7 : 12;
  auto echo=frame(0,0,255,protocol::kFrameBeacon);
  echo[protocol::kOffHopSrc]=1;echo[protocol::kOffHopDst]=0;
  auto reg=frame(0,255,2,protocol::kFrameNodeRegister);reg[protocol::kOffHopSrc]=1;
  if(name=="forward_turn")lora.sendRaw(reg.data(),reg.size());
  else lora.sendRaw(echo.data(),echo.size());
  auto own=frame(0,255,1,protocol::kFrameNodeRegister);own[protocol::kOffHopSrc]=1;
  if(name=="hold_rejected")fillQueue();else lora.sendRaw(own.data(),own.size());
  clock_ms=0xfffffd00u;done(clock_ms);
  if(name=="sf7_turn"){assert(uart.writes.size()==2 && !lora.queueHeld());return 0;}
  uint32_t first=clock_ms;assert(uart.writes.size()==1 && lora.queueHeld());
  if(name=="hold_rejected"){
   lora.holdQueue(200);
   assert(lora.sendRaw(reg.data(),reg.size())==LoraP2P::Status::TX_FAILED);
   advance(first+300);assert(lora.queueHeld() && uart.writes.size()==1);
  }else if(name=="overlap" || name=="welcome_return"){
   lora.holdQueue(15000);lora.holdQueue(20);
   auto welcome=frame(3,2,255,protocol::kFrameWelcome);welcome[protocol::kOffHopSrc]=1;
   const auto& f=name=="welcome_return"?welcome:reg;
   assert(lora.sendRaw(f.data(),f.size())==LoraP2P::Status::OK);
   assert(lora.relay_listen_ms_==0 && lora.otherQueueHeld() && uart.writes.size()==1);
   advance(first+14999);assert(uart.writes.size()==1);
   advance(first+15000);assert(uart.writes.size()==2);
  }else if(name=="forward_turn"){
   const uint32_t child_wait=1500+2*(500+lora.airtimeMs(5+protocol::kOverhead));
   advance(first+10492+child_wait-1);assert(uart.writes.size()==1);
   advance(first+10492+child_wait);assert(uart.writes.size()==2 && !lora.queueHeld());
  }else{
   advance(first+1200);assert(uart.writes.size()==1);
   assert(lora.sendRaw(reg.data(),reg.size())==LoraP2P::Status::OK);
   assert(uart.writes.size()==2 && lora.last_tx_[protocol::kOffOriginId]==2);
   assert(lora.txQueued()==1 && !lora.queueHeld());
   done(first+9900);assert(lora.queueHeld() && uart.writes.size()==2);
   lora.discardTxQueue();assert(!lora.queueHeld());
  }
 }else if(name=="recovery_ack" || name=="recovery_welcome" || name=="recovery_raw" || name=="recovery_next_part"){
  lora.sf_=12;lora.sec_enabled_=true;
  auto part=frame(0,255,2,protocol::kFrameNodeRegister);part[protocol::kOffHopSrc]=1;
  lora.sendRaw(part.data(),part.size());done(10000);
  const uint32_t finish=10000u+10492u+1500u+2*(500u+2794u);
  assert(lora.relay_listen_ms_==finish-10000);
  advance(22000);assert(lora.queueHeld());
  auto reply=frame(9,2,255,name=="recovery_ack"?protocol::kFrameAck:protocol::kFrameWelcome);
  reply[protocol::kOffHopSrc]=1;
  if(name=="recovery_raw"){
   auto command=frame(21,2,255,protocol::kFrameModbusRaw);command[protocol::kOffHopSrc]=1;
   lora.sendRaw(command.data(),command.size());
   advance(finish-1);assert(lora.queueHeld() && uart.writes.size()==1);
   advance(finish);assert(uart.writes.size()==2);
   done(finish+5000);advance(finish+30000);
   assert(uart.writes.size()==2);
  }else if(name=="recovery_next_part"){
   advance(finish-5);assert(lora.queueHeld());
   lora.sendRaw(part.data(),part.size());assert(uart.writes.size()==2 && !lora.relay_listen_ms_);
  }else{
   lora.sendRaw(reply.data(),reply.size());assert(uart.writes.size()==2 && !lora.relay_listen_ms_);
  }
 }else if(name=="other_profile" || name=="other_traffic" || name=="cad_meets_external_hold"){
  lora.sf_=name=="other_profile"?7:12;
  auto type=name=="other_traffic"?protocol::kFrameModbusRawReady:protocol::kFrameNodeRegister;
  auto f=frame(1,255,1,type);f[protocol::kOffHopSrc]=1;
  lora.sendRaw(f.data(),f.size());uart.feed("AT_BUSY_ERROR");lora.poll();
  if(name=="cad_meets_external_hold"){
   lora.holdQueue(30000);advance(lora.busy_at_ms_);assert(uart.writes.size()==1 && !lora.txTimeouts());
   advance(29999);assert(uart.writes.size()==1 && !lora.txTimeouts());
   advance(30000);assert(uart.writes.size()==2 && !lora.txTimeouts());
   advance(30000+lora.in_flight_guard_ms_);assert(lora.txTimeouts()==1);
  }else{assert(lora.busy_at_ms_==60);advance(60);assert(uart.writes.size()==2);}
 }else assert(false);
}
'''


class RegisterRelayTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver=(native.SRC/'lora.cpp').read_text()
        function=native.function(driver,'uint32_t LoraP2P::airtimeMs(size_t len_bytes) const')
        stub='uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}'
        assert native.HARNESS.count(stub)==1
        harness=native.HARNESS.replace(stub,'constexpr uint16_t kPreambleSymbols=8;\n'+function)
        cases=native.CASES[:native.CASES.index(' if(name=="firmware_only_queue"')]+CASES
        with patch.object(native,'HARNESS',harness),patch.object(native,'CASES',cases):
            native.TxAckTimingTests.setUpClass.__func__(cls)

    def test_register_timing(self):
        for mode in ('slow_cad','slow_cad_wrap','cancel_busy_own_register','echo_turn','forward_turn','sf7_turn','overlap',
                     'welcome_return','hold_rejected','recovery_ack','recovery_welcome','recovery_raw','recovery_next_part','other_profile','other_traffic','cad_meets_external_hold'):
            with self.subTest(mode=mode):
                native.TxAckTimingTests.check_case(self,mode)


if __name__=='__main__':
    unittest.main()
