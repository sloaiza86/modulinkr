"""Comprueba el turno posterior al DONE con el tiempo en aire y la cola de pendientes reales."""
import unittest
from unittest.mock import patch

import test_tx_ack_timing as native


CASES = r'''
 uint8_t route=2;
 static uint8_t hops=2;
 lora.setGatewayHopsCallback([](uint8_t){return hops;});
 lora.sf_=12;
 lora.sec_enabled_=true;
 if(name=="direct" || name=="clear" || name=="fast" || name=="relay" ||
    name=="backoff" || name=="long_config" || name=="missing_route"){
  if(name=="long_config")g_cfg.ack_timeout_ms=60000;
  if(name=="backoff")g_cfg.ack_timeout_ms=13000;
  if(name=="fast")lora.sf_=7;
  if(name=="clear")lora.sec_enabled_=false;
  if(name=="direct" || name=="clear" || name=="fast")route=255;
  if(name=="missing_route")hops=0;
  auto f=frame(390);f[protocol::kOffHopDst]=route;f.resize(92);
  lora.holdQueue(300);
  assert(lora.sendRaw(f.data(),f.size(),7100)==LoraP2P::Status::OK);
  float v[]={1.0};uint8_t st[]={0};assert(pending.push(390,v,st,1,0,255,0,7100));
  hops=1;
  advance(300);
  assert(!pending.firstExpired(clock_ms+50000,3000));
  const uint32_t start=UINT32_MAX-100;
  done(start);
  uint32_t wait=13590;
  if(name=="direct")wait=4257;
  if(name=="clear")wait=4093;
  if(name=="fast")wait=500;
  if(name=="missing_route")wait=lora.gatewayAckWait(92,15);
  assert(lora.ackGuardRemaining(start)==wait);
  assert(lora.modbusSamplingWindow(start+300,false)==false);
  const auto retry=std::max(g_cfg.ack_timeout_ms,wait);
  assert(!pending.firstExpired(start+retry-1,g_cfg.ack_timeout_ms));
  assert(pending.firstExpired(start+retry,g_cfg.ack_timeout_ms));
  if(name=="backoff"){
   auto* entry=pending.firstExpired(start+retry,g_cfg.ack_timeout_ms);
   pending.markRetry(*entry,start+retry);entry->timeout_ms=24000;
   clock_ms=start+retry;lora.sendRaw(f.data(),f.size(),7100);done(clock_ms+100);
   assert(entry->timeout_ms>=24000);
  }else{
   advance(start+wait-1);assert(lora.queueHeld());
   advance(start+wait);assert(!lora.queueHeld());
  }
 }else if(name=="frame_growth"){
  const size_t len=94;
  assert(lora.airtimeMs(len)==3777 && lora.airtimeMs(len+1)==3777 && lora.airtimeMs(len+2)==3941);
  assert(lora.gatewayAckWait(len,3)==3*2958+3777+3941+5*1299);
 }else if(name=="slow_custody"){
  submit(41,3);done(100);
  assert(lora.ackGuardRemaining(100)==500 && lora.modbusSamplingWindow(400,false));
  assert(!pending.firstExpired(3099,3000) && pending.firstExpired(3100,3000));
 }else if(name=="premature_ack"){
  auto f=frame(45);f[protocol::kOffHopDst]=2;f.resize(92);
  float v[]={1};uint8_t st[]={0};assert(pending.push(45,v,st,1,0,255,0,1000));
  lora.sendRaw(f.data(),f.size(),1000);done(100);
  advance(100+13590-1);handleAck(ack(45,1000));
  assert(!lora.queueHeld() && !pending.count());
 }else assert(false);
}
'''


class GatewayAckTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver = (native.SRC / 'lora.cpp').read_text()
        airtime = native.function(driver, 'uint32_t LoraP2P::airtimeMs(size_t len_bytes) const')
        stub = 'uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}'
        harness = native.HARNESS.replace(stub, 'constexpr uint16_t kPreambleSymbols=8;\n' + airtime)
        cases = native.CASES.split(' if(name=="firmware_only_queue"', 1)[0] + CASES
        with patch.object(native, 'HARNESS', harness), patch.object(native, 'CASES', cases):
            native.TxAckTimingTests.setUpClass.__func__(cls)

    def test_gateway_ack_timing(self):
        for case in ('direct', 'clear', 'fast', 'relay', 'backoff', 'long_config',
                     'missing_route', 'frame_growth', 'slow_custody', 'premature_ack'):
            with self.subTest(case=case):
                native.TxAckTimingTests.check_case(self, case)
