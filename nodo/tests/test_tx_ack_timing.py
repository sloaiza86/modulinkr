"""Ejecuta colas, temporizadores y rutas TX reales con UART y reloj simulados."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_route_trace import FS


SRC = Path(__file__).resolve().parents[1] / "src"


def function(source, signature):
    start = source.index(signature + " {")
    return source[start:source.index("\n}", start) + 2]


ARDUINO = r'''
#pragma once
#include <cstdint>
#include <cstddef>
#include <string>
#include <utility>
#include <vector>
uint32_t millis();
uint32_t esp_random();
void delay(uint32_t ms);
struct HardwareSerial {
 std::string rx,tx;std::vector<std::string> writes,controls;size_t pos=0;bool auto_control=true;
 std::vector<std::pair<size_t,bool>> drains;
 std::vector<std::pair<size_t,uint32_t>> gaps;
 bool measure_delays=false;
 void flush(bool tx_only){drains.emplace_back(tx.size(),tx_only);}
 int available(){return pos<rx.size();}
 int read(){return rx[pos++];}
 void print(const char* text){
  tx+=text;
  if(std::string(text)!="\r\n")return;
  if(tx.rfind("AT+PRECV=",0)==0){controls.push_back(tx);if(auto_control)feed("OK");}
  else writes.push_back(tx);
  tx.clear();
 }
 void write(char c){tx+=c;}
 void feed(const char* text){rx+=text;rx+="\r\n";}
};
'''

HARNESS = r'''
#include <cassert>
#include <cstring>
#include <cstdio>
#include <cstdarg>
#include <algorithm>
#include "pending.h"
#include "outbox.h"
#include <LittleFS.h>
#include "route_trace.h"
#include "replacement_radio.h"
#define private public
#include "lora.h"
#undef private
using std::min;using std::max;
namespace fwnet {bool firmwareOnly(){return false;}}
uint32_t clock_ms=0;
uint32_t millis(){return clock_ms;}
uint32_t esp_random(){return 0;}
HardwareSerial uart;
void delay(uint32_t ms){uart.gaps.emplace_back(uart.tx.size(),ms);if(uart.measure_delays)clock_ms+=ms;}
LoraP2P lora;
PendingQueue pending;
struct {uint32_t ack_timeout_ms=3000,send_interval_ms=10000;uint8_t max_retries=2,node_id=1;} g_cfg;
namespace diag {
std::vector<std::string> logs;
void log(const char*,const char*,const char* event,const char* fmt,...){
 char text[512];va_list args;va_start(args,fmt);vsnprintf(text,sizeof(text),fmt,args);va_end(args);
 logs.push_back(std::string(event)+" "+text);
}
bool has(const char* text){for(auto& l:logs)if(l.find(text)!=std::string::npos)return true;return false;}
}
constexpr uint32_t kBackoffCapMs=12000,kBackoffJitterMs=500,kSnBackoffMaxMs=60000;
uint8_t g_sn_path[]={1,2},g_sn_path_len=2;
bool g_outbox_inflight=false;
uint32_t g_lora_retx=0,g_sn_next_req_ms=0,g_sn_backoff_ms=5000;
enum class SnState { IDLE,DELIVER };
SnState g_sn_state=SnState::DELIVER;
struct {void lost(){} void ok(uint32_t){} } g_led_custody,g_led_lora;
uint8_t g_led_custody_target=0,g_led_parent=0,g_led_search_failures=0;
uint32_t g_lora_acked=0;
unsigned radio_link_recoveries=0;
void recordRadioLinkRecovery(){++radio_link_recoveries;}
Outbox outbox;
void relayDownlink(const LoraP2P::RxFrame&,const char*){}
struct {bool hasParent(){return true;}uint8_t parentId(){return 255;}void onDeliveryFail(){}void onDeliveryOk(){}} mesh;
unsigned retained=0;
void retainInOutbox(PendingQueue::Entry& e,const char*){++retained;pending.drop(e);}
uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}
void LoraP2P::checkMute(){}
void LoraP2P::checkRxSilence(){}
std::vector<uint8_t> frame(uint16_t seq,uint8_t dest=255,uint8_t origin=1,uint8_t type=protocol::kFrameTelemetryRoute){
 std::vector<uint8_t> f(protocol::kHeaderBytes+4);
 f[protocol::kOffHopDst]=dest;f[protocol::kOffFrameType]=type;f[protocol::kOffOriginId]=origin;f[protocol::kOffDestId]=dest;
 memset(f.data()+protocol::kOffOriginUid,origin,6);memset(f.data()+protocol::kOffDestUid,dest,6);
 memcpy(f.data()+protocol::kOffOriginBoot,&deviceid::currentStamp().boot,4);
 f[protocol::kOffSeqLow]=seq&255;f[protocol::kOffSeqHigh]=seq>>8;return f;
}
uint32_t last_ts=0;float last_value=0;uint8_t last_status=0;
LoraP2P::Status LoraP2P::sendTelemetry(uint16_t seq,uint32_t ts,const float* v,const uint8_t* s,uint8_t,uint8_t){
 last_ts=ts;last_value=v[0];last_status=s[0];auto f=frame(seq);return sendRaw(f.data(),f.size(),ts);
}
LoraP2P::Status LoraP2P::sendTelemetryCustody(uint16_t seq,uint32_t ts,const float* v,const uint8_t* s,uint8_t,uint8_t dest,const uint8_t*,uint8_t){
 last_ts=ts;last_value=v[0];last_status=s[0];auto f=frame(seq,dest);return sendRaw(f.data(),f.size(),ts);
}
bool allow_sample=false;uint32_t sample_duration=200;std::vector<uint32_t> samples;
bool g_sample_after_write=false;
uint32_t g_write_reply_ms=0;
bool fireLora(){if(!allow_sample)return false;samples.push_back(clock_ms);clock_ms+=sample_duration;return true;}
'''

CASES = r'''
void advance(uint32_t at){clock_ms=at;lora.poll();}
void done(uint32_t at){clock_ms=at;uart.feed("+EVT:TXP2P DONE");lora.poll();}
LoraP2P::RxFrame ack(uint16_t seq,uint32_t ts=1000,uint8_t responder=255,uint32_t boot=17){
 LoraP2P::RxFrame f{};f.frame_type=protocol::kFrameAck;f.origin_id=responder;f.dest_id=1;
 f.payload_length=11;memset(f.dest_uid,1,6);memset(f.identity.uid,responder,6);
 f.payload[2]=responder==255?protocol::kAckOk:protocol::kAckOkViaNbiot;
 memcpy(f.payload,&seq,2);memcpy(f.payload+3,&boot,4);memcpy(f.payload+7,&ts,4);
 return f;
}
void submit(uint16_t seq,uint8_t dest=255,uint32_t ts=1000){
 float v[]={12.5};uint8_t st[]={2};auto f=frame(seq,dest);
 assert(lora.sendRaw(f.data(),f.size(),ts)==LoraP2P::Status::OK);
 assert(pending.push(seq,v,st,1,clock_ms,dest,700,ts));
}
void fillQueue(){
 auto f=frame(400,255,1,protocol::kFrameHeartbeat);
 for(unsigned i=0;i<LoraP2P::kTxQueue;++i)assert(lora.sendRaw(f.data(),f.size())==LoraP2P::Status::OK);
}
int main(int argc,char** argv){
 assert(argc==2);std::string name=argv[1];
 deviceid::currentStamp().boot=17;memset(deviceid::currentStamp().uid,1,6);
 lora.uart_=&uart;lora.initialized_=true;lora.node_id_=1;
 lora.setTelemetryTxCallback(telemetryTxResult,500);
 if(name=="firmware_only_queue"){
  lora.holdQueue(1000);submit(1);
  auto control=frame(40,255,1,protocol::kFrameFwNetworkControl);
  assert(lora.sendRaw(control.data(),control.size())==LoraP2P::Status::OK);
  lora.setFirmwareOnly(true);advance(1000);
  assert(uart.writes.size()==1 && lora.txQueued()==0);
  assert(lora.last_tx_[protocol::kOffFrameType]==protocol::kFrameFwNetworkControl);
  assert(pending.firstExpired(clock_ms,3000)->tx_failed);
  auto telemetry=frame(2);
  assert(lora.sendRaw(telemetry.data(),telemetry.size())==LoraP2P::Status::TX_FAILED);
 }else if(name=="firmware_only_cad"){
  submit(1);uart.feed("AT_BUSY_ERROR");lora.poll();
  lora.setFirmwareOnly(true);advance(lora.busy_at_ms_);
  assert(uart.writes.size()==1 && !lora.tx_in_flight_ && !lora.busy_at_ms_);
  assert(pending.firstExpired(clock_ms,3000)->tx_failed);
 }else if(name=="queued_wait"){
  lora.holdQueue(10000);submit(1);submit(2);
  advance(9999);assert(uart.writes.empty() && !pending.firstExpired(clock_ms,3000));
  advance(10000);assert(uart.writes.size()==1 && !pending.firstExpired(clock_ms,3000));
  done(10050);assert(uart.writes.size()==1);
  advance(10549);assert(uart.writes.size()==1);
  advance(10550);assert(uart.writes.size()==2);
  done(10600);assert(!pending.firstExpired(13049,3000));
  auto* e=pending.firstExpired(13050,3000);assert(e && e->seq==1);
  uint8_t dest=0;assert(pending.ack(1,dest,255));
  assert(!pending.firstExpired(13599,3000));assert(pending.firstExpired(13600,3000)->seq==2);
 }else if(name=="guard_each_done"){
  submit(1);auto heartbeat=frame(90,255,1,protocol::kFrameHeartbeat);
  assert(lora.sendRaw(heartbeat.data(),heartbeat.size())==LoraP2P::Status::OK);
  done(100);advance(599);assert(uart.writes.size()==1);
  advance(600);assert(uart.writes.size()==2);done(650);
  clock_ms=3100;processAckTimeouts();assert(g_lora_retx==1);
  assert(lora.sendRaw(heartbeat.data(),heartbeat.size())==LoraP2P::Status::OK);
  done(3200);advance(3699);assert(uart.writes.size()==3);
  advance(3700);assert(uart.writes.size()==4);
  assert(!pending.firstExpired(9199,3000));assert(pending.firstExpired(9200,3000));
  assert(last_ts==1000 && last_value==12.5 && last_status==2);
 }else if(name=="cad_busy"){
  submit(1);
  for(int i=0;i<3;++i){
   uart.feed("AT_BUSY_ERROR");lora.poll();assert(!pending.firstExpired(clock_ms+3000,3000));
   advance(lora.busy_at_ms_);
  }
  uart.feed("AT_BUSY_ERROR");lora.poll();
  assert(lora.busyEvents()==4 && pending.firstExpired(clock_ms,3000)->tx_failed);
  assert(!lora.queueHeld());
 }else if(name=="raw_slot_from_done"){
  auto ready=frame(3,255,1,protocol::kFrameModbusRawReady);
  ready[protocol::kOffHopDst]=255;
  assert(lora.canSendRawReady());
  assert(lora.sendRaw(ready.data(),ready.size())==LoraP2P::Status::OK);
  assert(!lora.canSendRawReady() && !lora.queueHeld());
  assert(lora.rawReceiveTurn(clock_ms));
  uart.feed("AT_BUSY_ERROR");lora.poll();advance(lora.busy_at_ms_);
  assert(!lora.canSendRawReady() && !lora.queueHeld());
  submit(4);
  const auto sent=uart.writes.size();
  done(300);
  advance(2299);assert(lora.queueHeld() && !lora.canSendRawReady() && uart.writes.size()==sent);
  assert(lora.rawReceiveTurn(clock_ms));
  advance(2300);assert(!lora.queueHeld() && uart.writes.size()==sent+1);
  assert(!lora.rawReceiveTurn(clock_ms));
  done(2400);advance(2900);assert(lora.canSendRawReady());
  assert(lora.sendRaw(ready.data(),ready.size())==LoraP2P::Status::OK);
  uart.feed("AT_ERROR");lora.poll();assert(!lora.queueHeld() && !lora.rawReceiveTurn(clock_ms));
 }else if(name=="register_local_completion"){
  static unsigned calls=0;static bool sent=false;
  lora.setRegisterTxCallback([](uint8_t idx,uint8_t parent,uint32_t at,bool ok){
   assert(idx==2 && parent==3 && at==clock_ms);++calls;sent=ok;
  });
  auto foreign=frame(0,255,4,protocol::kFrameNodeRegister);
  foreign[protocol::kOffHopSrc]=1;foreign[protocol::kOffHopDst]=3;
  assert(lora.sendRaw(foreign.data(),foreign.size())==LoraP2P::Status::OK);
  auto own=foreign;own[protocol::kOffOriginId]=1;
  lora.register_tx_fragment_=2;
  assert(lora.sendRaw(own.data(),own.size())==LoraP2P::Status::OK);
  done(100);assert(calls==0 && lora.register_tx_fragment_==2);
  uart.feed("AT_BUSY_ERROR");lora.poll();advance(lora.busy_at_ms_);
  assert(calls==0);done(750);assert(calls==1 && sent);
  done(800);assert(calls==1 && lora.register_tx_fragment_==UINT8_MAX);
  lora.register_tx_fragment_=2;lora.holdQueue(1000);
  assert(lora.sendRaw(own.data(),own.size())==LoraP2P::Status::OK);
  lora.discardTxQueue();assert(calls==2 && !sent && lora.register_tx_fragment_==UINT8_MAX);
  lora.register_tx_fragment_=2;
  assert(lora.sendRaw(own.data(),own.size())==LoraP2P::Status::OK);
  advance(clock_ms+lora.in_flight_guard_ms_);assert(calls==3 && !sent);
  done(clock_ms+10);assert(calls==3);
 }else if(name=="early_ack" || name=="early_custody_ack"){
  const uint8_t dest=name=="early_ack"?255:3;
  submit(41,dest);submit(42,dest);done(100);advance(215);
  auto valid=ack(41,1000,dest);
  for(unsigned i=0;i<10;i++){
   auto bad=valid;
   switch(i){case 0:bad.payload[0]=99;break;case 1:bad.payload[2]=protocol::kAckDecodeError;break;
    case 2:++bad.payload[3];break;case 3:++bad.payload[7];break;case 4:bad.dest_uid[2]^=1;break;
    case 5:bad.identity.uid[1]^=1;break;case 6:bad.dest_id=2;break;case 7:bad.origin_id=4;break;
    case 8:bad.payload_length=8;break;case 9:bad.payload[2]^=5;break;}
   handleAck(bad);
   assert(g_lora_acked==0 && lora.queueHeld() && uart.writes.size()==1);
  }
  const unsigned expected_recoveries=dest==255 ? 1 : 0;
  handleAck(valid);assert(g_lora_acked==1 && radio_link_recoveries==expected_recoveries && !lora.queueHeld() && uart.writes.size()==2);
  assert(diag::has("remaining_ms=385 other_hold=0"));
  handleAck(valid);assert(g_lora_acked==1 && radio_link_recoveries==expected_recoveries && uart.writes.size()==2);
  done(300);assert(!pending.firstExpired(3299,3000) && pending.firstExpired(3300,3000)->seq==42);
 }else if(name=="overlapping_ack_hold"){
  clock_ms=0x80000000u;submit(1);done(clock_ms+10);advance(clock_ms+20);
  lora.holdQueue(150);submit(2);handleAck(ack(1));
  assert(lora.queueHeld() && lora.otherQueueHeld() && uart.writes.size()==1);
  assert(diag::has("remaining_ms=480 other_hold=1"));
  advance(clock_ms+149);assert(uart.writes.size()==1);advance(clock_ms+1);assert(uart.writes.size()==2);
  done(clock_ms+100);lora.holdQueue(2000);handleAck(ack(2));
  assert(lora.otherQueueHeld() && lora.modbusSamplingWindow(clock_ms+300));
  lora.discardTxQueue();assert(!lora.queueHeld());
 }else if(name=="same_sequence_different_capture"){
  submit(7,255,501);deviceid::currentStamp().boot=18;submit(7,255,502);
  done(100);advance(600);done(650);advance(660);
  handleAck(ack(7,501,255,17));assert(g_lora_acked==1 && lora.queueHeld());
  assert(diag::has("remaining_ms=0 other_hold=0"));
  handleAck(ack(7,502,255,17));assert(g_lora_acked==1 && lora.queueHeld());
  handleAck(ack(7,502,255,18));assert(g_lora_acked==2 && !lora.queueHeld());
  assert(diag::has("remaining_ms=490 other_hold=0"));
 }else if(name=="late_ack_before_retry_done"){
  submit(1);done(100);advance(3100);processAckTimeouts();
  assert(uart.writes.size()==2);handleAck(ack(1));assert(g_lora_acked==1 && !lora.queueHeld());
  done(3130);assert(!lora.queueHeld() && !pending.count());
 }else if(name=="ack_rollover"){
  clock_ms=UINT32_MAX-50;submit(1);done(UINT32_MAX-10);advance(5);handleAck(ack(1));
  assert(diag::has("remaining_ms=484 other_hold=0") && !lora.queueHeld());
  submit(2);done(50);lora.discardTxQueue();assert(!lora.queueHeld() && lora.ackGuardRemaining(100)==0);
 }else if(name=="receive_error_during_send"){
  uart.feed("+EVT:RXP2P RECEIVE ERROR");lora.poll();
  assert(lora.rxDiscarded()==1 && lora.txErrors()==0);
  assert(diag::has("radio.rx_error reason=rak_receive_error discarded=1"));
  submit(1);submit(2);
  uart.feed("+EVT:RXP2P RECEIVE ERROR");lora.poll();
  assert(lora.rxDiscarded()==2 && lora.txErrors()==0);
  assert(diag::has("radio.rx_error reason=rak_receive_error discarded=2"));
  assert(lora.tx_in_flight_ && lora.psend_no_done_==1 && uart.writes.size()==1);
  assert(!pending.firstExpired(5000,3000));
  done(100);assert(lora.txDone()==1 && lora.queueHeld());
  advance(599);assert(uart.writes.size()==1);
  advance(600);assert(uart.writes.size()==2);
 }else if(name=="rak_psend_pacing"){
  auto check_command=[](const std::vector<uint8_t>& bytes, bool paced){
   constexpr char hex_digits[]="0123456789ABCDEF";
   std::string expected="AT+PSEND=";
   for(uint8_t byte:bytes){expected+=hex_digits[byte >> 4];expected+=hex_digits[byte & 15];}
   expected+="\r\n";
   assert(uart.writes.size()==1 && uart.writes[0]==expected);
   assert(uart.drains.size()==uart.gaps.size());
   if(!paced){assert(uart.drains.empty());return;}
   assert(!uart.drains.empty());
   size_t previous=0;
   for(size_t i=0;i<uart.drains.size();++i){
    const auto drain=uart.drains[i];
    assert(drain.first>previous && drain.first-previous<=32 && drain.second);
    assert(uart.gaps[i].first==drain.first && uart.gaps[i].second==2);
    previous=drain.first;
   }
   assert(expected.size()-previous>=2 && expected.size()-previous<=32);
  };
  uart.measure_delays=true;
  for(size_t len:{size_t(58),size_t(59),size_t(65)}){
   std::vector<uint8_t> bytes(len);
   for(size_t i=0;i<len;++i)bytes[i]=uint8_t(i*13);
   const uint32_t start=clock_ms;
   lora.writePsend(bytes.data(),bytes.size());
   check_command(bytes,len>58);
   assert(clock_ms==start+2*uart.drains.size());
   uart.writes.clear();uart.drains.clear();uart.gaps.clear();
  }
  lora.discardTxQueue();
  clock_ms=100;
  auto telemetry=frame(17);telemetry.resize(242,0xa5);
  assert(lora.sendRaw(telemetry.data(),telemetry.size(),1000)==LoraP2P::Status::OK);
  float value[]={12.5};uint8_t status[]={0};
  assert(pending.push(17,value,status,1,clock_ms,255,700,1000));
  check_command(telemetry,true);
  assert(lora.in_flight_at_ms_==100 && lora.in_flight_guard_ms_==700);
  const uint32_t completion_deadline=lora.in_flight_at_ms_+lora.in_flight_guard_ms_;
  assert(clock_ms<completion_deadline && lora.tx_in_flight_);
  uart.feed("OK");lora.poll();assert(!lora.txDone() && lora.tx_in_flight_);
  advance(completion_deadline-1);assert(!lora.txTimeouts() && !pending.firstExpired(clock_ms,3000));
  done(completion_deadline);assert(lora.txDone()==1 && !lora.txTimeouts());
  assert(!pending.firstExpired(completion_deadline+2999,3000));
  advance(completion_deadline+220);handleAck(ack(17));assert(g_lora_acked==1 && !pending.count());
 }else if(name=="missing_done" || name=="ok_without_done"){
  const bool at_ok=name=="ok_without_done";
  submit(1);
  if(at_ok){uart.feed("OK");lora.poll();}
  advance(699);assert(!pending.firstExpired(clock_ms,3000));
  advance(700);assert(lora.txTimeouts()==1);
  assert(diag::has("radio.tx_completion_timeout"));
  const auto expected = "frame_type="+std::to_string(protocol::kFrameTelemetryRoute)+" seq=1 rf_bytes="+
                        std::to_string(frame(1).size())+" at_ok_seen="+(at_ok?"true":"false");
  assert(diag::has(expected.c_str()));
  assert(pending.firstExpired(clock_ms,3000)->tx_failed);
  assert(lora.tx_uncertain_ && lora.radioFaulted());
  auto f=frame(99);assert(lora.sendRaw(f.data(),f.size())==LoraP2P::Status::TX_FAILED);
  auto writes=uart.writes.size();advance(2000);assert(uart.writes.size()==writes);
  uart.feed("+EVT:TXP2P DONE");lora.poll();assert(lora.tx_uncertain_);
 }else if(name=="truncated_done"){
  submit(1);uart.feed((std::string(650,'x')+"TXP2P DONE").c_str());lora.poll();
  assert(lora.txDone()==0 && lora.tx_in_flight_);
  done(100);assert(lora.txDone()==1);
 }else if(name=="module_error"){
  submit(1);uart.feed("AT_ERROR");lora.poll();
  assert(pending.firstExpired(clock_ms,3000)->tx_failed && !lora.queueHeld());
 }else if(name=="discard_reset"){
  submit(1);submit(2);uart.feed("AT_BUSY_ERROR");lora.poll();
  lora.discardTxQueue();assert(!lora.busy_at_ms_ && !lora.last_tx_len_);
  auto* e=pending.firstExpired(clock_ms,3000);assert(e && e->seq==1 && e->tx_failed);pending.drop(*e);
  e=pending.firstExpired(clock_ms,3000);assert(e && e->seq==2 && e->tx_failed);
  advance(3000);assert(uart.writes.size()==1);
 }else if(name=="queue_rejected_retry" || name=="custody_queue_rejected"){
  submit(1,name=="custody_queue_rejected"?2:255);done(100);clock_ms=3100;lora.holdQueue(10000);fillQueue();
  processAckTimeouts();assert(g_lora_retx==0 && !pending.firstExpired(clock_ms,3000));
  assert(diag::has("lora.retry_deferred"));
  clock_ms=6100;assert(pending.firstExpired(clock_ms,3000)->retries==0);
  lora.discardTxQueue();processAckTimeouts();assert(g_lora_retx==1 && !pending.firstExpired(99999,3000));
  done(6150);auto* e=pending.firstExpired(12150,3000);assert(e && e->retries==1);
 }else if(name=="failed_attempts_retained"){
  submit(1);
  for(int i=0;i<3;++i){uart.feed("AT_ERROR");lora.poll();processAckTimeouts();}
  assert(g_lora_retx==2 && retained==1 && pending.count()==0);
 }else if(name=="custody_retry"){
  submit(7,2);done(100);clock_ms=3100;processAckTimeouts();
  assert(g_lora_retx==1 && !pending.firstExpired(99999,3000));done(3150);
  auto* e=pending.firstExpired(9150,3000);assert(e && e->dest==2 && e->retries==1);
  assert(last_ts==1000 && last_value==12.5 && last_status==2);
  processAckTimeouts();assert(g_lora_retx==1);
 }else if(name=="late_ack"){
  submit(1);done(100);clock_ms=3100;lora.holdQueue(1000);processAckTimeouts();
  uint8_t dest=0;assert(pending.ack(1,dest,255));
  advance(4100);done(4150);assert(pending.count()==0 && !pending.firstExpired(99999,3000));
 }else if(name=="foreign_telemetry"){
  float v[]={1};uint8_t st[]={0};pending.push(7,v,st,1,0,255,0,1000);
  auto f=frame(7,255,2);assert(lora.sendRaw(f.data(),f.size())==LoraP2P::Status::OK);
  done(100);assert(!lora.queueHeld() && !pending.firstExpired(10000,3000));
 }else if(name=="rollover"){
  clock_ms=0xffffff00u;submit(1);done(0xfffffff0u);
  advance(483);assert(lora.queueHeld());advance(484);assert(!lora.queueHeld());
  assert(!pending.firstExpired(2983,3000));assert(pending.firstExpired(2984,3000));
 }else if(name=="longer_hold"){
  submit(1);lora.holdQueue(2000);done(100);
  submit(2);
  advance(599);assert(!lora.modbusSamplingWindow(clock_ms));
  advance(600);assert(lora.modbusSamplingWindow(clock_ms) && !lora.modbusWindow(clock_ms));
  advance(1999);assert(lora.queueHeld());advance(2000);assert(!lora.queueHeld());
 }else if(name=="sampling_stall"){
  clock_ms=1000;sampleTick();clock_ms=50000;sampleTick();assert(samples.empty());
  allow_sample=true;sampleTick();assert(samples.size()==1);
  sampleTick();assert(samples.size()==1);clock_ms=60199;sampleTick();assert(samples.size()==1);
  clock_ms=60200;sampleTick();assert(samples.size()==2);
  clock_ms=1200000;sampleTick();sampleTick();assert(samples.size()==3);
  sample_duration=0;clock_ms=0xfffffff0u;sampleTick();assert(samples.size()==4);
  g_sample_after_write=true;g_write_reply_ms=clock_ms;
  clock_ms=983;sampleTick();assert(samples.size()==4&&g_sample_after_write);
  clock_ms=984;allow_sample=false;sampleTick();assert(samples.size()==4&&g_sample_after_write);
  clock_ms=990;allow_sample=true;sampleTick();sampleTick();
  assert(samples.size()==5&&!g_sample_after_write&&samples.back()==990);
  clock_ms=9983;sampleTick();assert(samples.size()==5);clock_ms=9984;sampleTick();assert(samples.size()==6);
  g_sample_after_write=true;sample_duration=200;clock_ms=19900;sampleTick();sampleTick();
  assert(samples.size()==7&&!g_sample_after_write);
  clock_ms=30099;sampleTick();assert(samples.size()==7);
  clock_ms=30100;g_sample_after_write=true;sampleTick();sampleTick();
  assert(samples.size()==8&&!g_sample_after_write);
  g_write_reply_ms=40000;g_sample_after_write=true;sample_duration=0;
  clock_ms=40300;sampleTick();assert(samples.size()==9&&g_sample_after_write);
  clock_ms=40999;sampleTick();assert(samples.size()==9);
  clock_ms=41000;sampleTick();assert(samples.size()==10&&!g_sample_after_write);
  clock_ms=50300;sampleTick();assert(samples.size()==11);
 }else assert(false);
}
'''


class TxAckTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver = (SRC / "lora.cpp").read_text()
        main = (SRC / "main.cpp").read_text()
        signatures = (
            "LoraP2P::Status LoraP2P::sendRaw(const uint8_t* frame, size_t len, uint32_t sample_ts)",
            "void LoraP2P::writePsend(const uint8_t* frame, size_t len)",
            "void LoraP2P::startTx(const uint8_t* frame, size_t len, uint32_t sample_ts, uint8_t gateway_hops)",
            "uint8_t LoraP2P::gatewayHops(const uint8_t* frame, size_t len) const",
            "uint32_t LoraP2P::gatewayAckWait(size_t len, uint8_t hops) const",
            "bool LoraP2P::ackMatchesLastSample(const RxFrame& ack, uint16_t seq, uint32_t boot, uint32_t ts) const",
            "LoraP2P::Status LoraP2P::sendRelaySample(const RxFrame& received, const uint8_t* frame, size_t len, uint32_t sample_ts)",
            "LoraP2P::Status LoraP2P::sendRelayAck(const RxFrame& ack, const uint8_t* frame, size_t len)",
            "LoraP2P::Status LoraP2P::sendRelayRegister(const RxFrame& received, const uint8_t* frame, size_t len)",
            "bool LoraP2P::enqueueTx(const uint8_t* frame, size_t len, uint32_t sample_ts)",
            "void LoraP2P::notifyTxResult(const uint8_t* frame, size_t len, uint32_t sample_ts, bool sent)",
            "void LoraP2P::clearInFlight()", "void LoraP2P::startNextQueued()",
            "void LoraP2P::discardObsoleteEchoes(uint32_t now)",
            "LoraP2P::EchoTurn LoraP2P::echoTurn(const uint8_t* frame, size_t len, uint32_t now) const",
            "uint32_t LoraP2P::releaseAckGuard(const RxFrame& ack, uint16_t seq, uint32_t boot, uint32_t ts)",
            "uint32_t LoraP2P::ackGuardRemaining(uint32_t now) const", "bool LoraP2P::otherQueueHeld() const",
            "void LoraP2P::holdQueue(uint32_t ms)", "bool LoraP2P::queueHeld() const",
            "void LoraP2P::poll()", "void LoraP2P::discardTxQueue()",
            "bool LoraP2P::advanceRxRearm()", "bool LoraP2P::handleRxRearmReply(const char* line)",
            "void LoraP2P::failRxRearm(const char* reason)",
            "void LoraP2P::recordMute(const char* reason)",
            "const char* LoraP2P::statusToString(Status s)",
        )
        signatures += ("bool LoraP2P::firmwareFrameAllowed(const uint8_t* frame,size_t length) const",
                       "void LoraP2P::clearGatewayRecoveryTransport()")
        bodies = "\n".join(function(driver, s) for s in signatures)
        bodies += function(driver, "bool LoraP2P::observeBootBanner(const char* line, const char* stage)")
        handler = function(driver, "void LoraP2P::handleLine(const char* line)")
        if getattr(cls, "include_radio_parser", False):
            bodies += function(driver, "int hexPair(char hi, char lo)") + handler
        else:
            bodies += handler[:handler.index("    // Formato del evento:")] + "\n}\n"
        for signature in ("uint32_t backoffTimeoutMs(uint8_t retries)",
                          "bool telemetryTxResult(uint16_t seq, uint8_t dest, uint32_t boot, uint32_t ts, const uint8_t* uid, const uint8_t* responder_uid, uint32_t at_ms, bool sent)",
                          "void handleAck(const LoraP2P::RxFrame& f)",
                          "void processAckTimeouts()"):
            bodies += function(main, signature)
        loop = function(main, "void loop()")
        sampling = loop[loop.index("    static uint32_t last_lora_ms"):loop.index("    // Recepción, reconciliación")]
        bodies += "\nvoid sampleTick(){\n" + sampling + "\n}\n"
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        path = Path(cls.folder.name)
        (path / "Arduino.h").write_text(ARDUINO)
        (path / "LittleFS.h").write_text(getattr(cls, "flash_fixture", FS))
        (path / "mbedtls").mkdir()
        (path / "mbedtls/ccm.h").write_text("#pragma once\nstruct mbedtls_ccm_context { int unused; };\n"
                                            "inline void mbedtls_ccm_free(mbedtls_ccm_context*) {}\n")
        (path / "test.cpp").write_text("#include <algorithm>\n" + HARNESS + bodies + CASES)
        cls.binary = path / "test"
        subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I"+str(path), "-I"+str(SRC),
                        str(path / "test.cpp"), str(SRC / "pending.cpp"), str(SRC / "outbox.cpp"), "-o", str(cls.binary)], check=True)

    def check_case(self, name):
        subprocess.run([str(self.binary), name], check=True, timeout=10)


for case in ("firmware_only_queue", "firmware_only_cad", "queued_wait", "guard_each_done", "cad_busy", "raw_slot_from_done", "register_local_completion", "early_ack", "early_custody_ack", "overlapping_ack_hold", "same_sequence_different_capture", "late_ack_before_retry_done", "ack_rollover", "receive_error_during_send", "rak_psend_pacing", "missing_done", "ok_without_done", "truncated_done", "module_error",
             "discard_reset", "queue_rejected_retry", "custody_retry", "late_ack",
             "foreign_telemetry", "rollover", "longer_hold", "sampling_stall",
             "custody_queue_rejected", "failed_attempts_retained"):
    setattr(TxAckTimingTests, "test_" + case, lambda self, name=case: self.check_case(name))


if __name__ == "__main__":
    unittest.main()
