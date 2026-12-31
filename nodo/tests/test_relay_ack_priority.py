"""Ejercita la entrega de la confirmación reenviada con la FIFO y las guardas reales."""
import unittest
from unittest.mock import patch
import test_tx_ack_timing as native

SETUP = r'''
 lora.sf_=12;
 lora.sec_enabled_=true;
 lora.setGatewayHopsCallback([](uint8_t){return uint8_t(1);});
 auto sample=frame(41,255,2,protocol::kFrameTelemetryRoute);
 sample.resize(92,0);
 sample[protocol::kOffHopSrc]=1;sample[protocol::kOffHopDst]=255;
 auto response=ack(41,991,255,17);
 response.dest_id=2;memset(response.dest_uid,2,6);response.hop_src=255;response.hop_dst=1;response.ttl=5;
 auto wire=frame(125,2,255,protocol::kFrameAck);
 wire.resize(69,0);wire[protocol::kOffHopSrc]=1;wire[protocol::kOffHopDst]=2;
 uint32_t t=name=="expire_wrap"?0xfffffff0u:200;
 clock_ms=t-1;
 assert(lora.sendRaw(sample.data(),sample.size(),991)==LoraP2P::Status::OK);
 if(name=="failed"){
  ++clock_ms;uart.feed("AT_ERROR");lora.poll();
  assert(lora.ackGuardRemaining(clock_ms)==0);return 0;
 }
 done(t);
 uint32_t remaining=lora.ackGuardRemaining(t);
 assert(remaining>500 && remaining<120000);
 assert(!lora.canSendRawReady());
 auto ackForward=[&](){return lora.sendRelayAck(response,wire.data(),wire.size());};
 auto busy=[&](uint16_t seq){
  auto msg=frame(seq,255,1,protocol::kFrameHeartbeat);
  assert(lora.sendRaw(msg.data(),msg.size())==LoraP2P::Status::OK);
 };
 auto seqInFlight=[&](){return int(lora.last_tx_[protocol::kOffSeqLow])+256*int(lora.last_tx_[protocol::kOffSeqHigh]);};
 if(name=="expire_wrap" || name=="expire"){
  lora.last_rx_ms_=t-300;
  assert(!lora.modbusSamplingWindow(t) && !lora.modbusSamplingWindow(t,false) && !lora.modbusWindow(t));
  advance(t+remaining-1);assert(lora.queueHeld() && !lora.canSendRawReady());
  advance(t+remaining);assert(!lora.queueHeld() && lora.canSendRawReady());
  assert(lora.modbusSamplingWindow(clock_ms) && lora.modbusWindow(clock_ms));
  return 0;
 }
 if(name=="wrong_seq" || name=="wrong_boot" || name=="wrong_ts" || name=="wrong_target_uid" ||
    name=="wrong_gateway_uid" || name=="wrong_status" || name=="wrong_origin" ||
    name=="wrong_destination" || name=="malformed"){
  if(name=="wrong_seq")response.payload[0]^=1;
  if(name=="wrong_boot")response.payload[3]^=1;
  if(name=="wrong_ts")response.payload[7]^=1;
  if(name=="wrong_target_uid")response.dest_uid[0]^=1;
  if(name=="wrong_gateway_uid")response.identity.uid[0]^=1;
  if(name=="wrong_status")response.payload[2]=protocol::kAckOkViaNbiot;
  if(name=="wrong_origin")response.origin_id=3;
  if(name=="wrong_destination")response.dest_id=3;
  if(name=="malformed")response.payload_length=10;
  ackForward();
  assert(lora.ackGuardRemaining(t)==remaining && lora.relay_ack_len_==0 && uart.writes.size()==1);
  return 0;
 }
 if(name=="late" || name=="late_superseded" || name=="old_ack_new_wait"){
  advance(t+remaining+40);t=clock_ms;
  assert(!lora.ackGuardRemaining(t));
  if(name=="late_superseded" || name=="old_ack_new_wait"){
   if(name=="late_superseded"){
    busy(555);
   }else{
    auto next=sample;
    assert(lora.sendRaw(next.data(),next.size(),992)==LoraP2P::Status::OK);
   }
   done(++t);
   uint32_t current=lora.ackGuardRemaining(t);
   lora.holdQueue(900);for(size_t i=0;i<LoraP2P::kTxQueue;++i)busy(300+i);
   assert(ackForward()==LoraP2P::Status::TX_FAILED && !lora.relay_ack_len_);
   assert(lora.txQueued()==LoraP2P::kTxQueue && lora.ackGuardRemaining(t)==current);
   assert((current>0)==(name=="old_ack_new_wait"));
   return 0;
  }
 }
 const bool raw=name=="raw_hold";
 uint32_t delay=raw?protocol::kRawListenMs:600;
 // Tras activarse una espera independiente, la prioridad no puede acortarla.
 if(raw){lora.raw_listening_=true;lora.raw_ready_done_ms_=t;}
 lora.holdQueue(delay);
 for(size_t i=0;i<LoraP2P::kTxQueue;++i)busy(300+i);
 size_t n=LoraP2P::kTxQueue;
 assert(lora.txQueued()>=n);
 if(name=="firmware_hold")lora.setFirmwareOnly(true);
 assert(ackForward()==LoraP2P::Status::OK);
 assert(lora.relay_ack_len_ && lora.otherQueueHeld() && uart.writes.size()==1);
 assert(!lora.canSendRawReady());
 if(name=="duplicate"){
  for(unsigned i=0;i<3;++i)assert(ackForward()==LoraP2P::Status::OK);
  assert(lora.txQueued()==n+1 && uart.writes.size()==1);
 }
 if(raw)assert(lora.rawReceiveTurn(t+delay-1));
 if(name=="reset"){
  lora.discardTxQueue();
  assert(!lora.queueHeld() && !lora.relay_ack_len_ && lora.txQueued()==0);
  advance(t+remaining+delay+1);
  assert(uart.writes.size()==1);return 0;
 }
 advance(t+delay-1);assert(uart.writes.size()==1);
 if(name=="wake_before_poll"){
  clock_ms=t+delay;
  auto next=frame(310,255,1,protocol::kFrameHeartbeat);
  assert(lora.sendRaw(next.data(),next.size())==LoraP2P::Status::TX_FAILED);
 }else advance(t+delay);
 assert(lora.last_tx_[protocol::kOffFrameType]==protocol::kFrameAck && seqInFlight()==125 && uart.writes.size()==2);
 if(raw)assert(!lora.rawReceiveTurn(t+delay));
 // Al salir el ACK se conservan el contenido y el orden de las cuatro entradas anteriores.
 for(size_t i=0;i<n;++i){
   done(t+delay+1+i);
   assert(lora.last_tx_[protocol::kOffFrameType]==protocol::kFrameHeartbeat && seqInFlight()==int(300+i));
 }
 done(t+delay+1+n);
 assert(!lora.tx_in_flight_ && !lora.relay_ack_len_ && lora.txQueued()==0 && uart.writes.size()==2+n);
 return 0;
}
'''

class ForwardAckReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver=(native.SRC/'lora.cpp').read_text()
        real_air=native.function(driver,'uint32_t LoraP2P::airtimeMs(size_t len_bytes) const')
        stub='uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}'
        harness=native.HARNESS.replace(stub,'constexpr uint16_t kPreambleSymbols=8;\n'+real_air)
        cases=native.CASES[:native.CASES.index(' if(name=="firmware_only_queue"')]+SETUP
        with patch.object(native,'HARNESS',harness),patch.object(native,'CASES',cases):
            native.TxAckTimingTests.setUpClass.__func__(cls)

    def test_forward_ack(self):
        for mode in ('expire','expire_wrap','failed','wrong_seq','wrong_boot','wrong_ts',
                     'wrong_target_uid','wrong_gateway_uid','wrong_status','wrong_origin','wrong_destination',
                     'malformed','priority','firmware_hold','raw_hold','reset','wake_before_poll','duplicate','late','late_superseded','old_ack_new_wait'):
            with self.subTest(mode=mode):
                native.TxAckTimingTests.check_case(self,mode)

if __name__=='__main__':unittest.main()
