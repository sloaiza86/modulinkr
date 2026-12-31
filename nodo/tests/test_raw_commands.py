"""Ejercita driver, flash y duplicados RAW con el código C++ real."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_write_commands import ARDUINO, FLASH

SRC = Path(__file__).resolve().parents[1] / 'src'


def raw_handlers():
    main = (SRC / 'main.cpp').read_text()
    pending = main[main.index('struct PendingRaw {'):main.index('void rawTick();')]
    reply = main[main.index('void replyRaw('):main.index('bool rawOperationsBusy()')]
    query = main[main.index('void handleRawQuery('):main.index('void handleRawFrame(')]
    return pending + reply + query


QUERY_RADIO = r'''
#include "protocol.h"
cfg::Config g_cfg;
struct {bool active=false;} g_write;
uint16_t g_lora_seq=10;
void nextSeq(){++g_lora_seq;}
bool busy=false;
bool rawOperationsBusy(){return busy;}
namespace nodeclock {
 uint32_t epoch=1000;
 bool synced(){return epoch!=0;}
 uint32_t epochNow(){return epoch;}
}
namespace diag { void log(const char*,const char*,const char*,const char*,...){} }
void publishRawFragment(uint8_t,const uint8_t*,size_t){assert(false);}
struct LoraP2P {
 enum class Status {OK};
 static const char* statusToString(Status){return "ok";}
 struct RxFrame {
  uint8_t payload[184]={},payload_length=21,origin_id=255,hop_src=255,hop_dst=2,dest_id=2;
 };
 struct Sent { uint8_t type; std::vector<uint8_t> bytes; };
 std::vector<Sent> sent;
 bool idle=true;
 bool canSendRawReady(){return idle;}
 void holdQueue(uint32_t){}
 Status sendRoute(uint8_t hop,uint8_t dest,uint16_t,uint8_t type,const uint8_t* p,uint8_t n,uint8_t){
  assert(hop==255 && dest==255);
  sent.push_back({type,std::vector<uint8_t>(p,p+n)});
  return Status::OK;
 }
} lora;
'''

QUERY_CASES = r'''
void testRawQuery(){
    files.clear();rawmodbus::begin();g_cfg.node_id=2;g_cfg.sf=7;
    g_cfg.n_devices=1;g_cfg.devices[0].slave_id=1;
    std::vector<uint8_t> adu(142);adu[0]=1;adu[1]=65;
    auto body=request(40,g_cfg,frame(adu));
    const auto fingerprint=rawmodbus::hash(body.data(),body.size());
    const uint8_t path[]={255,2};
    LoraP2P::RxFrame q;
    rawmodbus::put32(q.payload,40);rawmodbus::put32(q.payload+4,fingerprint);
    rawmodbus::put32(q.payload+8,1300);rawmodbus::put16(q.payload+12,body.size());q.payload[14]=7;
    auto ready=[&](int mask){
        lora.sent.clear();handleRawQuery(q);assert(lora.sent.size()==1);
        const auto& sent=lora.sent[0];assert(sent.type==protocol::kFrameModbusRawReady&&sent.bytes.size()==12);
        assert(rawmodbus::u32(sent.bytes.data())==40&&rawmodbus::u32(sent.bytes.data()+4)==fingerprint);
        assert(rawmodbus::u16(sent.bytes.data()+8)==body.size()&&sent.bytes[10]==7&&sent.bytes[11]==mask);
    };
    auto receive=[&](size_t offset){
        uint8_t fragment[140];size_t n=rawmodbus::fragment(fragment,40,body.data(),body.size(),offset);
        queueRaw(fragment,n,path,2);
    };
    ready(0);
    lora.sent.clear();g_cfg.sf=8;handleRawQuery(q);g_cfg.sf=7;
    q.hop_src=1;handleRawQuery(q);q.hop_src=255;
    lora.idle=false;handleRawQuery(q);lora.idle=true;
    busy=true;handleRawQuery(q);busy=false;
    q.payload[14]=0;handleRawQuery(q);q.payload[14]=7;
    q.payload_length=20;handleRawQuery(q);q.payload_length=21;
    nodeclock::epoch=1301;handleRawQuery(q);
    q.payload[15]=1;nodeclock::epoch=1331;handleRawQuery(q);assert(lora.sent.empty());
    nodeclock::epoch=1330;handleRawQuery(q);assert(lora.sent.size()==1);
    assert(lora.sent[0].bytes[3+12+8]==8);
    q.payload[15]=0;nodeclock::epoch=1000;
    uint8_t part[140];
    size_t count=rawmodbus::fragment(part,40,body.data(),body.size(),0);
    part[12+15]^=1;queueRaw(part,count,path,2);ready(1);
    receive(128);ready(0);assert(!g_raw.active);
    receive(128);ready(2);receive(0);assert(g_raw.active);
    q.payload[15]=1;lora.sent.clear();handleRawQuery(q);
    assert(lora.sent.size()==1&&lora.sent[0].type==protocol::kFrameModbusRawResult);
    assert(lora.sent[0].bytes[3+12+8]==0);
    Bus bus;ModbusRTU driver;driver.begin(bus,9600);
    const auto result=rawmodbus::execute(g_raw.body,g_raw.length,g_cfg,driver,1000,false);
    assert(result.state==1&&bus.calls==1);g_raw.active=false;g_raw.outcome=result.state;
    g_raw={};g_raw_assembly={};rawmodbus::begin();
    uint8_t encoded[272];auto size=rawmodbus::encodeResult(encoded,result);
    rawmodbus::put32(q.payload+16,rawmodbus::hash(encoded,size));q.payload[20]=1;
    lora.sent.clear();handleRawQuery(q);assert(lora.sent.size()==1);
    assert(lora.sent[0].type==protocol::kFrameModbusRawResult&&rawmodbus::u16(lora.sent[0].bytes.data()+3+10)==128);
    q.payload[16]^=1;lora.sent.clear();handleRawQuery(q);assert(lora.sent.size()==2&&bus.calls==1);
    q.payload[4]^=1;lora.sent.clear();handleRawQuery(q);assert(lora.sent.size()==1);
    assert(lora.sent[0].bytes[3+12+8]==4&&bus.calls==1);
    uint8_t fragment[140];
    for(size_t offset=0;offset<body.size();offset+=128){
        size_t n=rawmodbus::fragment(fragment,41,body.data(),body.size(),offset);
        queueRaw(fragment,n,path,2);
    }
    assert(!g_raw.active&&g_raw_assembly.mask==0&&bus.calls==1);
}
'''

HARNESS = r'''
#include <Arduino.h>
#include <LittleFS.h>
#include "raw_commands.h"
#include <cassert>
uint64_t clock_us=0;
bool flash_ok=true;
std::map<std::string,std::vector<uint8_t>> files;
struct Bus:Stream {
    int calls=0,mode=0;bool powercut=false;size_t pos=0;uint64_t ready=0;
    uint32_t character_us=0, response_delay_us=6000;
    std::vector<uint8_t> sent,reply;
    int available()override{return pos<reply.size()&&clock_us>=ready+pos*character_us;}
    int read()override{return available()?reply[pos++]:-1;}
    size_t write(const uint8_t* p,size_t n)override{
        ++calls;sent.assign(p,p+n);reply.clear();pos=0;
        clock_us+=n*character_us;
        ready=clock_us+response_delay_us;
        if(powercut)throw std::runtime_error("powercut");
        if(mode==1)return n;
        if(mode==2)reply={p[0],uint8_t(p[1]|0x80),2};
        else if(p[1]==3){const int count=p[4]*256+p[5];reply={p[0],p[1],uint8_t(count*2)};for(int i=0;i<count;++i){reply.push_back(0);reply.push_back(i);}}
        else if(p[1]==65)reply.assign(p,p+n-2);
        else reply.assign(p,p+6);
        const auto crc=rawmodbus::crc(reply.data(),reply.size());reply.push_back(crc);reply.push_back(crc>>8);
        if(mode==3)reply.back()^=1;
        if(mode==4&&reply.size()>5)reply.resize(3);
        if(mode==5)reply.resize(257);
        return n;
    }
    void flush()override{}
};
std::vector<uint8_t> frame(std::vector<uint8_t> bytes){const auto c=rawmodbus::crc(bytes.data(),bytes.size());bytes.push_back(c);bytes.push_back(c>>8);return bytes;}

void testSlowBusTiming() {
    Bus bus;
    bus.character_us = 5000;  // 12 bits por carácter a 2400 baudios.
    bus.response_delay_us = 25000;
    ModbusRTU driver;
    driver.begin(bus, 2400);
    uint8_t response[256];
    uint16_t received = 0;
    uint32_t elapsed = 0;

    std::vector<uint8_t> write_body = {1, 16, 0, 0, 0, 123, 246};
    write_body.resize(7 + 246);
    const auto write = frame(write_body);
    assert(driver.exchangeRaw(write.data(), write.size(), response, received, elapsed) == ModbusRTU::Status::OK);
    assert(bus.calls == 1 && received == 8 && elapsed > 1275);

    const auto read = frame({1, 3, 0, 0, 0, 125});
    assert(driver.exchangeRaw(read.data(), read.size(), response, received, elapsed) == ModbusRTU::Status::OK);
    assert(bus.calls == 2 && received == 255 && elapsed > 1300);
    assert(memcmp(response, bus.reply.data(), received) == 0);

    bus.mode = 1;
    assert(driver.exchangeRaw(write.data(), write.size(), response, received, elapsed) == ModbusRTU::Status::TIMEOUT);
    assert(bus.calls == 3 && received == 0 && elapsed >= 2275 && elapsed < 2290);

    bus.mode = 4;
    assert(driver.exchangeRaw(read.data(), read.size(), response, received, elapsed) == ModbusRTU::Status::SHORT_RESPONSE);
    assert(bus.calls == 4 && received == 3 && elapsed < 100);

    bus.mode = 5;
    assert(driver.exchangeRaw(read.data(), read.size(), response, received, elapsed) == ModbusRTU::Status::INVALID_RESPONSE);
    assert(bus.calls == 5 && received == sizeof(response));
}

std::vector<uint8_t> request(uint32_t id,const cfg::Config& config,const std::vector<uint8_t>& frame){
    std::vector<uint8_t> body(14+frame.size());rawmodbus::put32(body.data(),id);rawmodbus::put32(body.data()+4,1300);
    rawmodbus::put32(body.data()+8,rawmodbus::signature(config));rawmodbus::put16(body.data()+12,frame.size());memcpy(body.data()+14,frame.data(),frame.size());return body;
}
int main(){
    testSlowBusTiming();
    cfg::Config config;config.n_devices=1;config.devices[0].slave_id=1;
    ModbusRTU driver;Bus bus;driver.begin(bus,9600,100);rawmodbus::begin();
    auto read=frame({1,3,0,0,0,125});auto body=request(10,config,read);
    auto result=rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);
    if(result.state!=1||result.length!=255)fprintf(stderr,"state=%u bus=%u bytes=%u calls=%d duration=%lu\n",result.state,result.bus,result.length,bus.calls,static_cast<unsigned long>(result.elapsed));
    assert(result.state==1&&result.length==255&&bus.calls==1&&bus.sent==read);
    auto duplicate=rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);
    assert(duplicate.length==255&&bus.calls==1);
    rawmodbus::begin();duplicate=rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);
    assert(duplicate.length==255&&bus.calls==1);
    auto other=body;other[15]=4;assert(rawmodbus::execute(other.data(),other.size(),config,driver,1000,false).state==4);assert(bus.calls==1);
    body=request(11,config,read);assert(rawmodbus::execute(body.data(),body.size(),config,driver,1000,true).state==6);assert(bus.calls==1);
    auto changed=config;changed.baudrate=19200;assert(rawmodbus::execute(body.data(),body.size(),changed,driver,1000,false).state==5);assert(bus.calls==1);
    assert(rawmodbus::execute(body.data(),body.size(),config,driver,3000,false).state==2);assert(bus.calls==1);
    flash_ok=false;assert(rawmodbus::execute(body.data(),body.size(),config,driver,1000,false).state==9);assert(bus.calls==1);flash_ok=true;
    bus.mode=3;result=rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);assert(result.state==8&&result.bus==2&&result.length==255);
    body=request(12,config,read);bus.mode=1;result=rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);assert(result.state==8&&result.length==0&&result.bus==1);
    body=request(13,config,read);bus.mode=2;result=rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);assert(result.state==7&&result.bus==3&&result.length==5);
    std::vector<uint8_t> custom(254,0);custom[0]=1;custom[1]=65;custom=frame(custom);body=request(14,config,custom);bus.mode=0;
    result=rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);assert(result.state==1&&result.length==256&&bus.sent.size()==256);
    uint8_t encoded[272],fragment[140];const auto size=rawmodbus::encodeResult(encoded,result);assert(size==272);
    rawmodbus::Assembly assembly;auto part=rawmodbus::fragment(fragment,14,encoded,size,256);assert(!assembly.accept(fragment,part));
    part=rawmodbus::fragment(fragment,14,encoded,size,0);assert(!assembly.accept(fragment,part));
    part=rawmodbus::fragment(fragment,14,encoded,size,128);assert(assembly.accept(fragment,part));assert(memcmp(assembly.data,encoded,size)==0);
    body=request(15,config,frame({1,6,0,0,0,7}));bus.powercut=true;
    try{rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);assert(false);}catch(const std::runtime_error&){}
    const int calls=bus.calls;bus.powercut=false;rawmodbus::begin();
    result=rawmodbus::execute(body.data(),body.size(),config,driver,1000,false);assert(result.state==8&&bus.calls==calls);
    assert(rawmodbus::lookup(15,rawmodbus::hash(body.data(),body.size()),result)&&result.state==8&&result.elapsed==0);
    assert(rawmodbus::lookup(14,0,result)&&result.state==8);
    testRawQuery();
}
'''


class NativeRawTests(unittest.TestCase):
    def test_real_driver_and_executor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Arduino.h').write_text(ARDUINO)
            (root / 'LittleFS.h').write_text(FLASH)
            (root / 'esp_timer.h').write_text('#pragma once\n#include <cstdint>\nextern uint64_t clock_us;\ninline int64_t esp_timer_get_time(){return clock_us;}\n')
            program = HARNESS.replace('int main(){', QUERY_RADIO + raw_handlers() + QUERY_CASES + '\nint main(){')
            (root / 'main.cpp').write_text(program)
            subprocess.run(['c++', '-std=c++17', '-I' + str(root), '-I' + str(SRC),
                str(root / 'main.cpp'), str(SRC / 'modbus.cpp'), str(SRC / 'raw_commands.cpp'),
                '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)
