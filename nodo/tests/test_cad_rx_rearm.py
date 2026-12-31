"""Comprueba el rearme del receptor RAK tras CAD ocupado con la UART y el reloj simulados."""
import unittest
from unittest.mock import patch

import test_tx_ack_timing as timing


OBSERVE_RX = r'''
unsigned parsed = 0;
const char* LoraP2P::handleRawFrame(const uint8_t* bytes, size_t count, int16_t rssi, int8_t snr) {
 assert(rssi == -70 && snr == -2);
 if (count == 2) {
  assert(bytes[0] == 0xab && bytes[1] == 0xcd);
  ++parsed;
  return "observed";
 }
 assert(count >= protocol::kHeaderBytes && bytes[protocol::kOffFrameType] == protocol::kFrameAck);
 return bytes[protocol::kOffDestUid] == 1 ? "admitted" : "destination_uid_mismatch";
}
'''


CASES = r'''
 uart.auto_control=false;
 const uint32_t base=0xfffffff0u;
 clock_ms=base;
 auto receive=[](){uart.feed("+EVT:RXP2P:-70:-2:abcd");};
 auto stopOnly=[](){
  assert(uart.controls.size()==1 && uart.controls[0]=="AT+PRECV=0\r\n");
 };
 auto both=[](){
  assert(uart.controls.size()==2 && uart.controls[1]=="AT+PRECV=65533\r\n");
 };
 auto stopOk=[&](){uart.feed("OK");lora.poll();both();};
 auto listenOk=[&](){
  uart.feed("OK");lora.poll();
  assert(diag::has("radio.rx_rearm stage=listen result=ok"));
 };
 if(name=="ack_diagnostics") {
  const auto feed=[&](const std::vector<uint8_t>& frame_bytes){
   std::string line="+EVT:RXP2P:-70:-2:";
   for(uint8_t byte:frame_bytes){
    char hex[3];std::snprintf(hex,sizeof(hex),"%02X",unsigned(byte));line+=hex;
   }
   uart.feed(line.c_str());lora.poll();
  };
  auto candidate=frame(297,1,protocol::kAddrGateway,protocol::kFrameAck);
  feed(candidate);
  assert(diag::has("radio.ack_rx gateway_seq=297") && diag::has("rssi=-70 snr=-2 outcome=admitted"));
  diag::logs.clear();candidate[protocol::kOffDestUid]=2;
  feed(candidate);
  assert(diag::has("radio.ack_rx gateway_seq=297") && diag::has("outcome=destination_uid_mismatch"));
  diag::logs.clear();candidate[protocol::kOffDestId]=2;
  feed(candidate);
  assert(!diag::has("radio.ack_rx"));
 } else if(name=="busy_modbus_debug") {
  auto debug=frame(297,protocol::kAddrGateway,1,protocol::kFrameModbusDebug);
  debug[protocol::kOffHopSrc]=1;
  assert(lora.sendRaw(debug.data(),debug.size())==LoraP2P::Status::OK);
  submit(1);
  assert(uart.writes.size()==1 && lora.txQueued()==1);
  uart.feed("AT_BUSY_ERROR");lora.poll();stopOnly();
  assert(!lora.tx_in_flight_ && !lora.busy_retry_pending_ && lora.txQueued()==1);
  assert(lora.txDropped()==1 && !lora.txErrors() && !lora.txDone() && lora.busyEvents()==1);
  assert(diag::has("modbus.debug_tx_skipped seq=297 reason=channel_busy"));
  stopOk();receive();lora.poll();
  assert(parsed==1 && uart.writes.size()==1);
  listenOk();
  assert(uart.writes.size()==2 && lora.last_tx_[protocol::kOffFrameType]==protocol::kFrameTelemetryRoute);
  uart.feed("AT_BUSY_ERROR");lora.poll();
  const uint32_t retry_at=lora.busy_at_ms_;
  assert(lora.busy_retry_pending_ && lora.busyEvents()==2 && lora.txDropped()==1);
  uart.feed("OK");lora.poll();uart.feed("OK");lora.poll();
  assert(uart.controls.size()==4);
  advance(retry_at-1);assert(uart.writes.size()==2);
  advance(retry_at);assert(uart.writes.size()==3 && uart.writes[1]==uart.writes[2]);
  done(retry_at+100);handleAck(ack(1));
  assert(lora.txDone()==1 && g_lora_acked==1 && !pending.count() && !lora.radioFaulted());
 } else if(name=="lost_parent") {
  lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  auto& w=lora.relayRegisterWindow;w.reset(3);assert(w.observe(3,5,1,base));
  auto f=frame(0,255,1,protocol::kFrameNodeRegister);
  f[protocol::kOffHopSrc]=1;f[protocol::kOffHopDst]=3;
  static unsigned callbacks=0;
  lora.setRegisterTxCallback([](uint8_t part,uint8_t parent,uint32_t,bool sent){
   assert(part==2 && parent==3 && !sent);++callbacks;
  });
  lora.register_tx_fragment_=2;
  assert(lora.sendRaw(f.data(),f.size())==LoraP2P::Status::OK);
  w.close();uart.feed("AT_BUSY_ERROR");lora.poll();stopOnly();
  w.reset(4);stopOk();listenOk();advance(lora.busy_at_ms_);
  assert(!lora.tx_in_flight_ && !lora.busy_retry_pending_ && callbacks==1 && uart.writes.size()==1);
  receive();lora.poll();assert(parsed==1 && !lora.txDone());
 } else {
  submit(1);
  if(name=="exhausted" || name=="firmware_guard")lora.busy_tries_=LoraP2P::kBusyMaxTries;
  uart.feed("AT_BUSY_ERROR");uart.feed("OK");lora.poll();stopOnly();
  assert(!lora.canSendImmediately() && !lora.canSendRawReady() && !lora.txDone());
  if(name=="stop_error" || name=="stop_timeout" || name=="listen_error" || name=="listen_timeout"){
   const bool stop=name.find("stop_")==0;
   if(!stop)stopOk();
   if(name.find("error")!=std::string::npos)uart.feed("AT_BUSY_ERROR");
   else {advance(base+1499);assert(!lora.radioFaulted());clock_ms=base+1500;}
   lora.poll();assert(lora.tx_uncertain_ && lora.radioFaulted() && uart.writes.size()==1);
   assert(diag::has(stop ? "stage=stop result=" : "stage=listen result="));
   assert(diag::has(name.find("error")!=std::string::npos?"result=error":"result=timeout"));
   assert(pending.firstExpired(clock_ms,3000)->tx_failed && lora.busyEvents()==1);
   uart.feed("OK");uart.feed("AT_BUSY_ERROR");uart.feed("+EVT:TXP2P DONE");receive();lora.poll();
   assert(parsed==1 && lora.radioFaulted() && !lora.txDone() && lora.busyEvents()==1);
   auto f=frame(2);assert(lora.sendRaw(f.data(),f.size())==LoraP2P::Status::TX_FAILED);
  } else if(name=="exhausted" || name=="firmware_guard") {
   assert(!lora.tx_in_flight_);
   const bool firmware=name=="firmware_guard";
   if(firmware){lora.setFirmwareOnly(true);lora.holdQueue(500);}
   auto f=frame(2,255,1,firmware?protocol::kFrameFwNetworkControl:protocol::kFrameHeartbeat);
   assert(lora.sendRaw(f.data(),f.size())==LoraP2P::Status::OK && uart.writes.size()==1);
   stopOk();receive();listenOk();assert(parsed==1);
   if(firmware){advance(base+499);assert(uart.writes.size()==1);advance(base+500);}
   assert(uart.writes.size()==2 && lora.last_tx_[protocol::kOffFrameType]==f[protocol::kOffFrameType]);
   assert(lora.busyEvents()==1 && !lora.txDone() && !lora.txTimeouts());
  } else {
   assert(name=="serialized");
   lora.holdQueue(500);
   receive();uart.feed("+EVT:RXP2P RECEIVE ERROR");uart.feed("+EVT:TXP2P DONE");
   advance(base+100);stopOnly();assert(parsed==1 && lora.rxDiscarded()==1 && !lora.txDone());
   uart.feed("OK");uart.feed("OK");receive();lora.poll();both();
   assert(!diag::has("stage=listen result=ok") && parsed==2 && uart.writes.size()==1);
   uart.feed("+EVT:OTHER ERROR");receive();advance(base+200);
   assert(parsed==3 && !lora.radioFaulted() && !lora.txErrors());
   listenOk();advance(base+499);assert(uart.writes.size()==1 && !lora.txDone());
   advance(base+500);assert(uart.writes.size()==2 && lora.busy_tries_==1);
   done(base+510);assert(lora.txDone()==1 && !lora.txTimeouts());
  }
 }
}
'''


class CadRxRearmTests(unittest.TestCase):
    include_radio_parser = True

    @classmethod
    def setUpClass(cls):
        driver = (timing.SRC / "lora.cpp").read_text()
        airtime = timing.function(driver, "uint32_t LoraP2P::airtimeMs(size_t len_bytes) const")
        harness = timing.HARNESS.replace(
            "uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}",
            "constexpr uint16_t kPreambleSymbols=8;\n" + airtime,
        ) + OBSERVE_RX
        cases = timing.CASES.split(' if(name=="firmware_only_queue"')[0] + CASES
        with patch.object(timing, "HARNESS", harness), patch.object(timing, "CASES", cases):
            timing.TxAckTimingTests.setUpClass.__func__(cls)

    def test_rearm(self):
        for case in ("serialized", "lost_parent", "exhausted", "firmware_guard",
                     "stop_error", "stop_timeout", "listen_error", "listen_timeout"):
            with self.subTest(case=case):
                timing.TxAckTimingTests.check_case(self, case)

    def test_ack_receive_diagnostics(self):
        timing.TxAckTimingTests.check_case(self, "ack_diagnostics")

    def test_busy_modbus_debug_yields_to_queued_telemetry(self):
        timing.TxAckTimingTests.check_case(self, "busy_modbus_debug")
