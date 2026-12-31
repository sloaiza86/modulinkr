from identity_fixture import CPP as IDENTITY_CPP
"""Comprueba catálogo, fragmentación, sobre seguro y reensamblado del registro."""
import ast
from dataclasses import dataclass, field
import json
import hashlib
import logging
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

from test_write_commands import SRC, ARDUINO

SERVICE = SRC.parents[1] / 'gateway/pi-service'
sys.path.insert(0, str(SERVICE))
import identity as node_identity
import protocol
from buffer import GatewayBuffer
from identity import WireIdentity, incident as identity_incident, pending_address_change, quarantine as identity_quarantine


def functions(source, signature):
    start = 0
    bodies = []
    while True:
        start = source.find(signature, start)
        if start < 0:
            return '\n'.join(bodies)
        end = source.index('\n}', start) + 2
        bodies.append(source[start:end])
        start = end


CCM = r'''
#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <iostream>
struct mbedtls_ccm_context {};
inline void hex(const uint8_t* p,size_t n){for(size_t i=0;i<n;++i)printf("%02x",p[i]);}
inline int mbedtls_ccm_encrypt_and_tag(mbedtls_ccm_context*,size_t n,
 const uint8_t* nonce,size_t nonce_len,const uint8_t* aad,size_t aad_len,
 const uint8_t* input,uint8_t* output,uint8_t* tag,size_t tag_len){
 std::cout<<"CCM ";hex(nonce,nonce_len);std::cout<<" ";hex(aad,aad_len);
 std::cout<<" ";hex(input,n);std::cout<<std::endl;
 std::string encrypted;if(!(std::cin>>encrypted)||encrypted.size()!=2*(n+tag_len))return -1;
 for(size_t i=0;i<n+tag_len;++i){
  const auto value=uint8_t(std::stoul(encrypted.substr(2*i,2),nullptr,16));
  if(i<n)output[i]=value;else tag[i-n]=value;
 }
 return 0;
}
'''


HARNESS = r'''
#include <Arduino.h>
#include <ArduinoJson.h>
#include <algorithm>
#include <cassert>
#include <iostream>
#include "replacement_radio.h"
#define private public
#include "lora.h"
#undef private
#include "config.h"
#include "write_commands.h"
#include "raw_commands.h"
#include "route_trace.h"
using std::min;
using std::max;
uint32_t clock_ms=0;
uint64_t clock_us=0;
struct { unsigned cfg_rollbacks=0; } g_health;
namespace health { void save(decltype(g_health)&) {} }
bool samples_saved=true;
const char* prepareConfigSamples(uint8_t){return samples_saved?nullptr:"pending_samples_save_failed";}
struct { bool confirmed=false; } g_led_custody;
struct { unsigned lastPublishedBatchId(){return 0;} } nbsvc;
namespace configstore {
unsigned restored=0, cleared=0;
bool awaiting=false, writable=true;
bool awaitingUsbConfirmation(){return awaiting;}
bool awaitingRemoteConfirmation(){return false;}
bool revertTrial(const char*){++restored;++cleared;return true;}
bool confirmTrial(uint32_t){if(!writable)return false; awaiting=false;++cleared;return true;}
}
struct { unsigned restarts=0; void restart(){++restarts;} } ESP;
uint32_t millis(){return clock_ms;}
uint32_t esp_random(){return 0;}
namespace nodeclock {bool synced(){return true;}uint32_t epochNow(){return 1791837005+clock_ms/1000;}}
namespace diag {void log(const char*,const char*,const char*,const char*,...) {}}
struct {
 uint8_t parent=255;
 bool hasParent(){return parent!=0;}
 uint8_t parentId(){return parent;}
 uint8_t ownHop(){return parent==255 ? 1 : 2;}
} mesh;
cfg::Config g_cfg;
LoraP2P lora;
bool g_registered=false,g_lora_ready=true;
constexpr uint32_t kTrialWindowMs=240000;
uint32_t g_registration_trial_ms=kTrialWindowMs,g_firmware_trial_ms=kTrialWindowMs,g_trial_start_ms=0;
uint8_t g_config_trial_parts=0,g_config_trial_retry_parts=0;
uint32_t g_config_trial_reply_ms=0,g_fw_trial_start=0;
bool g_config_direct_retry_granted=false;
bool g_trial_active=false,g_fw_trial_active=false;
size_t g_reg_catalog_len=0;
uint8_t g_reg_frag_total=1,g_reg_frag_next=0;
uint8_t g_reg_parent=0;
bool g_reg_tx_pending=false, g_reg_recovery=false, reject=false;
uint32_t emitted_ts=0;
constexpr uint32_t kAckGuardMs=500;
constexpr uint16_t kPreambleSymbols=8;
uint32_t g_reg_next_ms=0,g_reg_backoff_ms=5000;
std::vector<std::vector<uint8_t>> sent;
void LoraP2P::startTx(const uint8_t*,size_t,uint32_t,uint8_t){assert(false);}
uint8_t LoraP2P::gatewayHops(const uint8_t*,size_t) const{return 0;}
LoraP2P::Status LoraP2P::sendRelaySample(const RxFrame&,const uint8_t* f,size_t n,uint32_t ts){return sendRaw(f,n,ts);}
LoraP2P::Status LoraP2P::sendRelayRegister(const RxFrame&,const uint8_t*,size_t){assert(false);return Status::INVALID_ARGS;}
LoraP2P::Status LoraP2P::sendRelayAck(const RxFrame&,const uint8_t*,size_t){assert(false);return Status::INVALID_ARGS;}
LoraP2P::Status LoraP2P::sendRaw(const uint8_t* p,size_t n,uint32_t sample_ts){
 if(reject)return Status::TX_FAILED;
 assert(n<=protocol::kOverhead+protocol::kMaxPayload);
 assert(crc16(p,n-2)==(uint16_t(p[n-2])|uint16_t(p[n-1])<<8));
 if(p[protocol::kOffFrameType]==protocol::kFrameTelemetryRoute){
  assert(sample_ts);emitted_ts=sample_ts;return Status::OK;
 }
 sent.emplace_back(p,p+n);std::cout<<"RAW ";hex(p,n);std::cout<<std::endl;
 return Status::OK;
}
'''


CASES = r'''
void complete(bool sent_ok){
 auto& frame=sent.back();lora.notifyTxResult(frame.data(),frame.size(),0,sent_ok);
}
void sendRound(){
 g_reg_frag_next=0;g_reg_next_ms=clock_ms;g_reg_backoff_ms=kRegBackoffMinMs;
 configureFragments();assert(g_reg_frag_total>0);
 std::cout<<"CAT ";hex(g_reg_catalog,g_reg_catalog_len);std::cout<<std::endl;
 std::string tag;std::cin>>tag;assert(deviceid::parse(tag.c_str(),8,deviceid::currentStamp().catalog));
 const size_t before=sent.size();
 for(uint8_t i=0;i<g_reg_frag_total;++i){
  registrationTick(clock_ms);assert(sent.size()==before+i+1);
  registrationTick(clock_ms);assert(sent.size()==before+i+1);
  assert(g_reg_tx_pending && g_reg_frag_next==i);
  complete(true);assert(!g_reg_tx_pending);
  clock_ms=g_reg_next_ms;
 }
 assert(g_reg_frag_next==0);
}
int main(int argc,char** argv){
 assert(argc==2);std::string json;std::getline(std::cin,json);char error[256];
 if(!cfg::load(json.c_str(),g_cfg,error,sizeof(error))){std::cerr<<error;return 2;}
 deviceid::currentAddress()=g_cfg.node_id;memset(deviceid::currentStamp().uid,g_cfg.node_id,6);
 lora.initialized_=true;lora.sec_enabled_=g_cfg.security_enabled;lora.ccm_ready_=true;
 lora.node_id_=g_cfg.node_id;lora.network_id_=g_cfg.network_id;lora.ttl_=g_cfg.max_ttl;
 lora.setRegisterTxCallback(registerTxResult);
 const std::string mode=argv[1];
 if(mode=="catalog"){
  g_reg_catalog_len=buildCatalog(g_reg_catalog,sizeof(g_reg_catalog),g_cfg);
  assert(g_reg_catalog_len>0);sendRound();
 }else if(mode=="sizes"){
  for(const size_t n:{size_t(1),size_t(219),size_t(220),size_t(429),size_t(2048)}){
   g_reg_catalog_len=n;for(size_t i=0;i<n;++i)g_reg_catalog[i]=uint8_t(i);
   sendRound();
  }
 }else if(mode=="beacon_origin"){
  const deviceid::Stamp root{{8,7,6,5,4,3}, 174, {}};
  for(uint16_t seq : {9, 13}){
   assert(lora.sendBeaconEcho(seq,1,255,4,1710000042,1710000042,root)==LoraP2P::Status::OK);
   const auto& bytes=sent.back();
   uint32_t boot=0;memcpy(&boot,bytes.data()+protocol::kOffOriginBoot,4);
   assert(boot==root.boot && memcmp(bytes.data()+protocol::kOffOriginUid,root.uid,6)==0);
   assert(memcmp(bytes.data()+protocol::kOffTxUid,deviceid::currentStamp().uid,6)==0);
   assert(bytes[protocol::kOffTxCounter]==sent.size() && bytes[protocol::kOffTtl]==4);
   assert(bytes[protocol::kOffSeqLow]==seq);
  }
 }else if(mode=="telemetry"){
  float values[]={2.25f,-1.5f};uint8_t quality[]={0,7},path[]={g_cfg.node_id,2};
  uint8_t payload[14]={};
  const uint8_t expected[]={4,3,2,1,0,0,16,64,0,0,192,191,0,7};
  assert(encodeTelemetry(payload,0x01020304,values,quality,2)==sizeof(expected));
  assert(memcmp(payload,expected,sizeof(expected))==0);
  assert(lora.sendTelemetry(7,1,nullptr,quality,1,255)==LoraP2P::Status::INVALID_ARGS);
  assert(lora.sendTelemetryCustody(7,1,values,nullptr,1,2,path,2)==LoraP2P::Status::INVALID_ARGS);
  assert(lora.sendTelemetry(7,1,values,quality,0,255)==LoraP2P::Status::INVALID_ARGS);
  assert(lora.sendTelemetryCustody(7,1,values,quality,LoraP2P::kMaxValues+1,2,path,2)==LoraP2P::Status::INVALID_ARGS);
  assert(lora.sendTelemetry(7,1790000001,values,quality,1,255)==LoraP2P::Status::OK);
  assert(emitted_ts==1790000001);
  assert(lora.sendTelemetryCustody(7,1790000021,values,quality,1,2,path,2)==LoraP2P::Status::OK);
  assert(emitted_ts==1790000021);
 }else if(mode=="recovery"){
  g_reg_catalog_len=200;configureFragments();assert(g_reg_frag_total==2);
  reject=true;registrationTick(clock_ms);assert(!g_reg_tx_pending && sent.empty());
  reject=false;clock_ms=1000;registrationTick(clock_ms);assert(g_reg_tx_pending);
  clock_ms=2700;registrationTick(clock_ms);assert(sent.size()==1 && g_reg_frag_next==0);
  complete(false);registrationTick(clock_ms);assert(sent.size()==1 && !g_reg_tx_pending);
  clock_ms=g_reg_next_ms;registrationTick(clock_ms);complete(true);assert(g_reg_frag_next==1);
  clock_ms=g_reg_next_ms;registrationTick(clock_ms);assert(g_reg_tx_pending);
  mesh.parent=2;registrationTick(clock_ms);assert(g_reg_frag_next==0 && !g_reg_tx_pending);
  complete(true);assert(g_reg_frag_next==0 && lora.queueHeld());
  clock_ms=g_reg_next_ms;registrationTick(clock_ms);complete(true);assert(g_reg_frag_next==1);
  mesh.parent=0;registrationTick(clock_ms);assert(g_reg_frag_next==0);
  mesh.parent=255;registrationTick(clock_ms);assert(g_reg_tx_pending);complete(true);
  lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  clock_ms=g_reg_next_ms;registrationTick(clock_ms);complete(true);
  assert(!g_registered && g_reg_frag_next==0 && lora.queueHeld());
  const auto last_done=clock_ms;
  clock_ms=last_done+3293;assert(lora.queueHeld());
  clock_ms=last_done+3294;assert(!lora.queueHeld());
  assert(g_reg_next_ms==last_done+kRegBackoffMinMs);
  clock_ms=g_reg_next_ms;registrationTick(clock_ms);complete(true);
  const auto intermediate=clock_ms;
  assert(g_reg_frag_next==1 && g_reg_next_ms==intermediate+3294);
  clock_ms=intermediate+1000;registrationTick(clock_ms);
  assert(!g_reg_tx_pending && lora.queueHeld());
  clock_ms=intermediate+3294;registrationTick(clock_ms);assert(g_reg_tx_pending);
 }else if(mode=="relay_timing"){
  mesh.parent=2;lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;g_trial_active=true;
  g_reg_catalog_len=200;configureFragments();assert(g_reg_frag_total==2);
  registrationTick(clock_ms);complete(false);
  assert(g_registration_trial_ms==kTrialWindowMs);
  clock_ms=g_reg_next_ms;registrationTick(clock_ms);complete(true);
  const auto full_turn=lora.frameAirtimeMs(242)+1500;
  assert(g_reg_next_ms==clock_ms+full_turn && lora.queueHeld());
  const auto first_budget=g_registration_trial_ms;
  assert(first_budget>kTrialWindowMs && first_budget<2*kTrialWindowMs);
  clock_ms=g_reg_next_ms-1;registrationTick(clock_ms);assert(!g_reg_tx_pending);
  ++clock_ms;registrationTick(clock_ms);complete(true);
  const auto tail_turn=lora.frameAirtimeMs(18+2+protocol::kSecOverhead)+1500;
  const auto welcome_turn=2*(kAckGuardMs+lora.frameAirtimeMs(5+protocol::kSecOverhead));
  assert(g_reg_next_ms==clock_ms+tail_turn+welcome_turn);
  const auto second_budget=g_registration_trial_ms;assert(second_budget>first_budget);
  clock_ms=g_reg_next_ms;registrationTick(clock_ms);complete(true);
  assert(g_registration_trial_ms==second_budget);
 }else if(mode=="first_usb_trial"){
  configstore::awaiting=true;
  trialTick(900000);
  assert(configstore::awaiting && !configstore::restored && !configstore::cleared && !ESP.restarts);
  g_registered=true;configstore::writable=false;
  trialTick(900001);assert(configstore::awaiting && !configstore::cleared);
  configstore::writable=true;
  trialTick(904999);assert(configstore::awaiting);
  trialTick(905001);assert(!configstore::awaiting && configstore::cleared==1 && !ESP.restarts);
 }else if(mode=="relay_config_trial"){
  mesh.parent=2;lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  g_trial_active=g_fw_trial_active=true;g_reg_catalog_len=1194;configureFragments();
  assert(g_reg_frag_total==7);updateRegisterParent(0);
  auto done=[&](uint8_t index,uint32_t age,bool sent){
   clock_ms=g_trial_start_ms+age;
   g_reg_tx_pending=true;g_reg_frag_next=index;
   registerTxResult(index,mesh.parent,clock_ms,sent);
  };
  // Se incluyen el cruce de millis() y la repetición de una parte tras cambiar de padre.
  g_trial_start_ms=0xffffff00u;
  done(0,120000,false);assert(g_registration_trial_ms==240000);
  for(uint8_t index=0;index<7;++index){
   const uint32_t age=160000+index*60000u;
   assert(age<g_registration_trial_ms);
   assert(lora.relayRegisterWindow.observe(2,9,index+1,g_trial_start_ms+age-9000));
   done(index,age,true);
   assert(g_registration_trial_ms==240000+(index+1)*60000u);
   assert(g_firmware_trial_ms==240000+min(240000u,4u*(index+1)*8692u));
   const uint32_t before=g_registration_trial_ms;
   done(index,age+2000,true);assert(g_registration_trial_ms==before);
  }
  assert(g_registration_trial_ms==660000 && g_firmware_trial_ms==480000);
  mesh.parent=3;updateRegisterParent(clock_ms);done(0,530000,true);
  assert(g_registration_trial_ms==660000);mesh.parent=2;updateRegisterParent(clock_ms);
  trialTick(g_trial_start_ms+659999);assert(g_trial_active && !ESP.restarts);
  samples_saved=false;
  trialTick(g_trial_start_ms+660000);assert(g_trial_active && !configstore::restored && !ESP.restarts);
  samples_saved=true;
  trialTick(g_trial_start_ms+664999);assert(g_trial_active && !ESP.restarts);
  trialTick(g_trial_start_ms+665000);assert(!g_trial_active && configstore::restored==1 && ESP.restarts==1);
  g_trial_active=true;
  g_registration_trial_ms=240000;g_config_trial_parts=0;g_firmware_trial_ms=240000;
  lora.relayRegisterWindow.reset(2);lora.relayRegisterWindow.observe(2,10,1,g_trial_start_ms+1000);
  done(0,10000,true);assert(g_registration_trial_ms==250000);
  done(1,250000,true);assert(g_registration_trial_ms==250000);
  trialTick(g_trial_start_ms+249999);assert(g_trial_active && ESP.restarts==1);
  trialTick(g_trial_start_ms+250000);assert(!g_trial_active && ESP.restarts==2);
  g_trial_active=true;g_registered=true;
  trialTick(g_trial_start_ms+249999);assert(!g_trial_active && ESP.restarts==2);
  g_registered=false;g_config_trial_parts=0;g_registration_trial_ms=240000;g_firmware_trial_ms=240000;
  done(0,10000,true);assert(g_registration_trial_ms==240000 && g_firmware_trial_ms==274768);
  g_trial_active=true;lora.sf_=7;g_firmware_trial_ms=240000;
  done(0,10000,true);assert(g_registration_trial_ms==240000 && g_firmware_trial_ms==240000);
 }else if(mode=="relay_recovery_deadline"){
  mesh.parent=2;lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  g_trial_active=g_fw_trial_active=g_reg_recovery=true;g_reg_catalog_len=1194;
  configureFragments();updateRegisterParent(0);g_trial_start_ms=0xffffff00u;
  g_config_trial_parts=7;g_registration_trial_ms=660000;g_firmware_trial_ms=480000;
  auto done=[&](uint8_t index,uint32_t age,bool sent,uint16_t seq){
   clock_ms=g_trial_start_ms+age;
   assert(lora.relayRegisterWindow.observe(2,11,seq,clock_ms-9000));
   g_reg_tx_pending=true;g_reg_frag_next=index;registerTxResult(index,2,clock_ms,sent);
  };
  done(0,575000,true,1);assert(g_config_trial_retry_parts==1 && g_registration_trial_ms==720000);
  done(0,600000,true,2);assert(g_config_trial_retry_parts==1 && g_registration_trial_ms==720000);
  done(1,658330,false,3);assert(g_config_trial_retry_parts==1);
  done(1,659000,true,4);assert(g_config_trial_retry_parts==2 && g_registration_trial_ms==780000);
  trialTick(g_trial_start_ms+660000);assert(g_trial_active);
  // Tras agotar el crédito solo queda la bajada de un WELCOME ya solicitado.
  g_config_trial_retry_parts=7;
  done(1,779000,true,5);assert(g_registration_trial_ms==780000 && g_config_trial_reply_ms>780000);
  const uint32_t last=g_config_trial_reply_ms;
  done(0,780100,true,6);assert(g_config_trial_reply_ms==last && g_config_trial_retry_parts==7);
  trialTick(g_trial_start_ms+last-1);assert(g_trial_active && g_firmware_trial_ms==480000);
  trialTick(g_trial_start_ms+last);assert(!g_trial_active && ESP.restarts==1);
 }else if(mode=="limits"){
  uint8_t data[228]={};
  const uint8_t max=lora.sec_enabled_ ? 182 : 190;
  assert(lora.sendNodeRegister(255,0,1,data,max)==LoraP2P::Status::OK);
  const size_t count=sent.size();
  assert(lora.sendNodeRegister(255,0,1,data,max+1)==LoraP2P::Status::INVALID_ARGS);
  assert(lora.sendNodeRegister(255,0,1,nullptr,1)==LoraP2P::Status::INVALID_ARGS);
  assert(lora.sendNodeRegister(255,0,1,data,0)==LoraP2P::Status::INVALID_ARGS);
  assert(lora.sendNodeRegister(255,0,0,data,1)==LoraP2P::Status::INVALID_ARGS);
  assert(lora.sendNodeRegister(255,1,1,data,1)==LoraP2P::Status::INVALID_ARGS);
  assert(sent.size()==count);
  lora.initialized_=false;
  assert(lora.sendNodeRegister(255,0,1,data,1)==LoraP2P::Status::NOT_INITIALIZED);
 }else assert(false);
}
'''


class RegisterFragmentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESCCM
        except ImportError:
            raise unittest.SkipTest('Se requiere cryptography para el puente CCM nativo')
        cls.cipher = AESCCM(bytes(16), tag_length=4)
        main = (SRC / 'main.cpp').read_text()
        driver = (SRC / 'lora.cpp').read_text()
        writer = (SRC / 'write_commands.cpp').read_text()
        constants = main[main.index('constexpr uint32_t kRegBackoffMinMs'):main.index('// ----- Supervisión de la radio')]
        catalog = main[main.index('size_t buildCatalog('):main.index('// ----- ts de captura')]
        signature = writer[writer.index('uint32_t signature('):writer.index('void begin()')]
        raw_source = (SRC / 'raw_commands.cpp').read_text()
        raw_signature = raw_source[raw_source.index('uint32_t signature('):raw_source.index('void begin()')]
        count = main[main.index('    if (g_reg_catalog_len > 0) {'):main.index('    // El driver Modbus se configura antes del banner:')]
        version = re.search(r'MODULINKR_FIRMWARE_VERSION "([^"]+)"', main).group(1)
        bodies = '\n'.join(functions(driver, s) for s in (
            'LoraP2P::Status LoraP2P::sendNodeRegister(', 'LoraP2P::Status LoraP2P::sendBeaconEcho(',
            'static size_t encodeTelemetry(',
            'LoraP2P::Status LoraP2P::sendTelemetry(', 'LoraP2P::Status LoraP2P::sendTelemetryCustody(',
            'void LoraP2P::notifyTxResult(', 'uint32_t LoraP2P::gatewayAckWait(',
            'uint32_t LoraP2P::airtimeMs(', 'bool LoraP2P::otherQueueHeld(', 'uint32_t LoraP2P::ackGuardRemaining(', 'bool LoraP2P::queueHeld(', 'void LoraP2P::holdQueue(',
            'LoraP2P::Status LoraP2P::buildAndSend(',
            'mbedtls_ccm_context* LoraP2P::gatewayRecoveryCipher(',
            'bool LoraP2P::replacementConfigured(',
            'uint32_t LoraP2P::ownSecTs(',
            'void LoraP2P::buildNonce(', 'void LoraP2P::buildAad(',
            'uint16_t LoraP2P::crc16(',
            'const char* LoraP2P::statusToString(',
        ))
        source = (HARNESS + constants + '\nuint8_t g_reg_catalog[kCatalogMax];\n'
                  + 'const char* firmwareIdentity(){return "' + version + '+0231e715bdb1";}\n'
                  + 'namespace writecmd {\n' + signature + '}\nnamespace rawmodbus {\n' + raw_signature + '}\n' + catalog + bodies
                  + functions(main, 'void updateRegisterParent(') + functions(main, 'void registerTxResult(')
                  + functions(main, 'void registrationTick(') + functions(main, 'void trialTick(')
                  + '\nvoid configureFragments(){\n' + count + '\n}\n' + CASES)
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        root = Path(cls.folder.name)
        arduino = ARDUINO.replace('inline uint32_t millis(){return clock_us/1000;}',
                                  'uint32_t millis();')
        (root / 'Arduino.h').write_text(arduino.replace('struct Console {', 'struct Console { void flush(){}') + '\nstruct HardwareSerial {};\n')
        (root / 'mbedtls').mkdir()
        (root / 'mbedtls/ccm.h').write_text(CCM)
        (root / 'test.cpp').write_text(IDENTITY_CPP+source)
        cls.binary = root / 'test'
        library = SRC.parent / '.pio/libdeps/atom-lite/ArduinoJson/src'
        subprocess.run(['clang++', '-std=c++17', '-Wno-deprecated-declarations',
                        '-DARDUINOJSON_ENABLE_ARDUINO_STRING=0',
                        '-DARDUINOJSON_ENABLE_ARDUINO_STREAM=0',
                        '-DARDUINOJSON_ENABLE_ARDUINO_PRINT=0',
                        '-I', str(root), '-I', str(SRC), '-I', str(library),
                        str(root / 'test.cpp'), str(SRC / 'config.cpp'),
                        '-o', str(cls.binary)], check=True)
        tree = ast.parse((SERVICE / 'gateway_service.py').read_text())
        definitions = [node for node in tree.body if
                       (isinstance(node, ast.ClassDef) and node.name in ('CatalogRegistration', 'CompletedRegistration')) or
                       (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                        and node.targets[0].id.startswith('REGISTER_'))]
        names = ('_handle_register', '_register_idle_s', '_expire_registrations',
                 '_registration_for_gateway', '_reject_registration', '_accept_registration_identity',
                 '_welcome_replay_gap_s')
        methods = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name in names]
        namespace = dict(protocol=protocol, time=time, hashlib=hashlib, dataclass=dataclass, field=field,
                         identity_incident=identity_incident, identity_quarantine=identity_quarantine,
                         pending_address_change=pending_address_change, node_identity=node_identity,
                         LOG=logging.getLogger(__name__))
        exec(compile(ast.Module(body=definitions + methods, type_ignores=[]), '<gateway register>', 'exec'), namespace)
        cls.service_type = type('RegistrationService', (types.SimpleNamespace,), {name: namespace[name] for name in names})

    def run_native(self, profile, secure=True, mode='catalog'):
        config = json.loads((SRC.parent / 'tests' / 'fixtures' / profile).read_text())
        config['transport']['lora']['security'] = dict(enabled=secure, key='00' * 16)
        process = subprocess.Popen([str(self.binary), mode], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, bufsize=1)
        groups = []
        frames = []
        try:
            process.stdin.write(json.dumps(config) + '\n')
            process.stdin.flush()
            for line in process.stdout:
                fields = line.strip().split()
                if fields[0] == 'CCM':
                    nonce, aad, plain = map(bytes.fromhex, fields[1:])
                    process.stdin.write(self.cipher.encrypt(nonce, plain, aad).hex() + '\n')
                    process.stdin.flush()
                elif fields[0] == 'CAT':
                    frames = []
                    groups.append((bytes.fromhex(fields[1]), frames))
                    process.stdin.write(hashlib.sha256(groups[-1][0]).hexdigest()[:16]+"\n")
                    process.stdin.flush()
                elif fields[0] == 'RAW':
                    raw = bytes.fromhex(fields[1])
                    self.assertLessEqual(len(raw), 242)
                    parsed = protocol.parse_frame(raw, key=bytes(16) if secure else None)
                    self.assertNotIn('error', parsed)
                    if mode == 'beacon_origin':
                        self.assertEqual(parsed['frame_type'], protocol.FRAME_BEACON)
                        self.assertEqual((parsed['device_uid'], parsed['boot_id']), ('080706050403', 174))
                        self.assertEqual((parsed['hop_src'], parsed['parent'], parsed['epoch']), (1, 255, 1710000042))
                    else:
                        self.assertEqual(parsed['frame_type'], protocol.FRAME_NODE_REGISTER)
                    frames.append(parsed)
                else:
                    self.fail(line)
            process.stdin.close()
            self.assertEqual(process.wait(timeout=10), 0, process.stderr.read())
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()
        return groups

    def check_reassembly(self, profile, secure, expected_size=None):
        groups = self.run_native(profile, secure)
        self.assertEqual(len(groups), 1)
        catalog, frames = groups[0]
        if expected_size is not None: self.assertEqual(len(catalog), expected_size)
        self.assertGreater(len(catalog), 219)
        self.assertEqual([len(f['catalog_frag']) for f in frames], [min(182,len(catalog)-i) for i in range(0,len(catalog),182)])
        self.assertEqual(b''.join(f['catalog_frag'] for f in frames), catalog)
        with tempfile.TemporaryDirectory() as tmp:
            buffer = GatewayBuffer(str(Path(tmp) / 'buffer.db'))
            self.addCleanup(buffer.close)
            with patch('identity.host_uid', return_value='ff' * 6):
                wire = WireIdentity(buffer.conn)
            welcomes = []
            service = self.service_type(reg_partial={}, reg_completed={}, buf=buffer, identity=wire,
                                        n_reg=0, n_drop=0, sf=7, bw_khz=125, max_ttl=4, ack_window_s=1,
                                        sec_key=bytes(16) if secure else None,
                                        send_welcome=lambda *args: welcomes.append(args))
            origin = frames[0]['origin_id']

            def binding():
                return buffer.conn.execute(
                    'SELECT uid,boot,conflict FROM identity_bindings WHERE origin=?', (origin,)).fetchone()

            for frame in reversed(frames[1:]):
                self.assertTrue(service._registration_for_gateway(frame))
                service._handle_register(frame)
                self.assertEqual(welcomes, [])
                self.assertIsNone(binding())
            self.assertTrue(service._registration_for_gateway(frames[0]))
            service._handle_register(frames[0])
            self.assertEqual(welcomes, [(frames[0]['origin_id'], frames[0]['hop_src'], protocol.ACK_OK)])
            self.assertEqual(binding(), (frames[0]['device_uid'], frames[0]['boot_id'], 0))
            self.assertEqual(service.n_reg, 1)
            stored = buffer.catalog_get(frames[0]['origin_id'])
            self.assertEqual(len(stored['writes']), 4)
            self.assertTrue(stored['write_capable'])
            if profile == 'sensor-controls.json':
                self.assertEqual([a['read_channels'] for a in stored['writes']],[[2],[3],[2],[]])
                self.assertTrue(stored['writes'][2]['ui']['advanced'])
                self.assertTrue(stored['writes'][3]['ui']['advanced'])
            else:
                self.assertEqual(stored['writes'][1]['ui']['kind'],'select')
                self.assertEqual(stored['writes'][2]['ui']['kind'],'select')

    def test_environment_operation_catalog_with_security(self):
        self.check_reassembly('sensor-controls.json', True)

    def test_environment_catalog_without_security(self):
        self.check_reassembly('sensor-controls.json', False)

    def test_supernode_catalog_with_security(self):
        self.check_reassembly('motion-controls.json', True)

    def test_fragment_boundaries_and_full_capacity(self):
        for secure in (True, False):
            for catalog, frames in self.run_native('sensor-controls.json', secure, 'sizes'):
                self.assertEqual(len(frames), (len(catalog) + 181) // 182)
                self.assertEqual([f['frag_idx'] for f in frames], list(range(len(frames))))
                self.assertTrue(all(f['frag_total'] == len(frames) for f in frames))
                self.assertTrue(all(0 < len(f['catalog_frag']) <= 182 for f in frames))
                self.assertEqual(b''.join(f['catalog_frag'] for f in frames), catalog)

    def test_echo_keeps_root_session_and_uses_a_nonce_from_the_relay(self):
        for secure in (True, False):
            self.run_native('sensor-controls.json', secure, 'beacon_origin')

    def test_driver_limits_with_security(self):
        self.run_native('sensor-controls.json', True, 'limits')

    def test_failed_fragment_parent_change_and_sf12_welcome_window(self):
        self.run_native('sensor-controls.json', True, 'recovery')

    def test_sf12_relay_forwarding_and_bounded_trial_progress(self):
        self.run_native('sensor-controls.json', True, 'relay_timing')

    def test_first_usb_profile_waits_for_reachability_and_can_retry_receipt(self):
        self.run_native('sensor-controls.json', True, 'first_usb_trial')

    def test_sf12_slow_config_trial_uses_distinct_completed_parts_and_observed_turns(self):
        self.run_native('sensor-controls.json', True, 'relay_config_trial')

    def test_sf12_config_allows_one_recovery_round_and_the_last_welcome_in_flight(self):
        self.run_native('sensor-controls.json', True, 'relay_recovery_deadline')

    def test_radio_queue_receives_capture_timestamp_for_gateway_and_custody(self):
        for secure in (True, False):
            self.run_native('sensor-controls.json', secure, 'telemetry')

    def test_driver_limits_without_security(self):
        self.run_native('sensor-controls.json', False, 'limits')


if __name__ == '__main__':
    unittest.main()
