// Ejecuta los módulos reales con flash, reloj, radio y módem simulados.
#include "runtime.h"
#include "firmware_network.h"
#include "fwbcast.h"
#include "fwota.h"
#include "protocol.h"
#include <ArduinoJson.h>
#include <iostream>
#include <sstream>

uint32_t epoch_now=1800000000;
size_t slots=32;
bool outbox_ok=true;
uint8_t deployment_uid[6]={},own_uid[6]={},key[16]={};
const uint8_t radio_root_uid[6]={0x20,0x20,0x30,0x40,0x50,0xFF};
uint8_t address=1;
esp_partition_t old_partition{"ota_0",4096};
fwnet::Hooks hooks;

// Se conserva el manejador de main.cpp; solo se simulan los puertos de salida.
bool g_registered=true;
struct {bool hasParent(){return true;} uint8_t parentId(){return protocol::kAddrGateway;}} mesh;
struct {uint8_t node_id=1;bool super_node=true,relay_enabled=true;} g_cfg;
namespace nodeclock {
bool synced(){return epoch_now!=0;}
uint32_t epochNow(){return epoch_now;}
}
namespace deviceid {
bool deployment(uint8_t* out){memcpy(out,deployment_uid,6);return true;}
bool gateway(uint8_t* out){memcpy(out,radio_root_uid,6);return true;}
void text(const uint8_t* in,size_t n,char* out){for(size_t i=0;i<n;++i)snprintf(out+2*i,3,"%02x",in[i]);}
}
struct Radio {
    enum class Status {OK};
    void setFirmwareOnly(bool){}
    struct RxFrame {
        uint8_t hop_src=0,hop_dst=0,origin_id=0,dest_id=0,ttl=0,frame_type=0;
        struct {uint8_t uid[6]={};} identity;
        uint8_t payload[fwnet::kMaxWire]={};size_t payload_length=0;
    };
    Status sendRoute(uint8_t next,uint8_t dest,uint16_t,uint8_t type,const uint8_t* body,size_t n,uint8_t ttl=0) {
        std::cout<<"H "<<unsigned(next)<<' '<<unsigned(dest)<<' '<<unsigned(type)<<' '<<unsigned(ttl)<<' ';
        for(size_t i=0;i<n;++i)std::cout<<"0123456789abcdef"[body[i]>>4]<<"0123456789abcdef"[body[i]&15];
        std::cout<<'\n';return Status::OK;
    }
    void forwardFrame(const RxFrame& f,uint8_t next){sendRoute(next,f.dest_id,0,f.frame_type,f.payload,f.payload_length,f.ttl-1);}
} lora;
using LoraP2P=Radio;
bool g_lora_ready=true;
uint16_t g_lora_seq=0;
void nextSeq(){++g_lora_seq;}
struct {
    bool available=true;
    bool ready(){return available;}
    bool publishMessage(const char*,const char* json){std::cout<<"M "<<json<<'\n';return true;}
} nbsvc;
#include "main_firmware_routes.h"

std::vector<uint8_t> fromHex(const std::string& text) {
    std::vector<uint8_t> out;
    for(size_t i=0;i+1<text.size();i+=2)out.push_back(std::stoul(text.substr(i,2),nullptr,16));
    return out;
}
void printHex(const char* type,const uint8_t* bytes,size_t length) {
    std::cout<<type<<' ';
    constexpr const char* digits="0123456789abcdef";
    for(size_t i=0;i<length;++i)std::cout<<digits[bytes[i]>>4]<<digits[bytes[i]&15];
    std::cout<<'\n';
}
void beginNetwork() {
    fwnet::begin(true,key,deployment_uid,own_uid,address,hooks);
}
void boot() {
    fwota::beginReport();fwota::begin();fwbcast::begin("0.0.1+000000000001");beginNetwork();
}
int main(int argc,char** argv) {
    if(argc!=5)return 2;
    address=std::stoul(argv[1]);
    g_cfg.node_id=address;
    auto deployment=fromHex(argv[2]),own=fromHex(argv[3]),secret=fromHex(argv[4]);
    if(deployment.size()!=6 || own.size()!=6 || secret.size()!=16)return 2;
    memcpy(deployment_uid,deployment.data(),6);memcpy(own_uid,own.data(),6);memcpy(key,secret.data(),16);
    other_flash[&old_partition]=std::vector<uint8_t>(4096,0x55);
    running_partition=&old_partition;image_state=ESP_OTA_IMG_VALID;
    hooks.epoch=[](){return epoch_now;};hooks.freeSlots=[](){return slots;};hooks.busy=[](){return fwota::pendingVerify();};
    hooks.storageOk=[](){return outbox_ok;};
    hooks.emit=[](const uint8_t* p,size_t n){printHex("R",p,n);return true;};
    hooks.data=[](uint32_t xfer,uint16_t index,const uint8_t* bytes,size_t n,bool){
        uint8_t body[166];fwnet::put32(body,xfer);fwnet::put16(body+4,index);memcpy(body+6,bytes,n);
        printHex("D",body,n+6);return true;
    };
    hooks.install=[](uint32_t xfer,const uint8_t* sha){
        if(fwota::install(xfer,sha,[](){return true;})==fwota::Result::INSTALLING) {
            fwbcast::reset();running_partition=boot_partition;next_partition=&old_partition;
            image_state=ESP_OTA_IMG_PENDING_VERIFY;boot();
        }
    };
    boot();
    std::string line;
    while(std::getline(std::cin,line)) {
        std::istringstream command(line);std::string op,hex,source;unsigned cellular=0;
        command>>op;
        if(op=="C") {command>>hex>>cellular;auto bytes=fromHex(hex);fwnet::control(bytes.data(),bytes.size(),cellular);}
        else if(op=="D") {
            command>>source>>hex;auto uid=fromHex(source),bytes=fromHex(hex);
            if(uid.size()==6 && bytes.size()>6)fwnet::receive(uid.data(),fwnet::u32(bytes.data()),fwnet::u16(bytes.data()+4),bytes.data()+6,bytes.size()-6);
        } else if(op=="REPORT") {
            std::string action;
            command>>clock_ms>>action;
            if(action=="start")fwota::record(42,nullptr,fwota::Phase::RECEIVE,fwota::Cause::RECEIVE_IDLE);
            if(action=="ack")fwota::acknowledge(fwota::report().id,42);
            fwResultTick(millis());
        } else if(op=="T") {
            command>>epoch_now>>clock_ms>>slots;
            if(fwota::pendingVerify() && fwnet::cellularContact() && fwota::confirmRunning()) {
                const auto report=fwota::report();fwota::record(report.xfer,report.sha,fwota::Phase::BOOT,fwota::Cause::CONFIRMED);
            }
            fwnet::tick(clock_ms);
        } else if(op=="B")boot();
        else if(op=="U") {
            unsigned next_address;
            command>>next_address;
            const bool saved=fwbcast::checkpointForRestart();
            std::cout<<"H "<<saved<<'\n';
            if(saved) {
                address=g_cfg.node_id=next_address;
                boot();
            }
        }
        else if(op=="FAIL") {unsigned mode=0;command>>mode;fs_fail=mode;}
        else if(op=="O") {command>>outbox_ok;}
        else if(op=="P") {unsigned n;command>>n;uint8_t path[16];for(unsigned i=0;i<std::min(16u,n);++i){unsigned part;command>>part;path[i]=part;}fwnet::replyRoute(path,std::min(16u,n));}
        else if(op=="Z") {unsigned size;command>>size;partition.size=size;flash.resize(size,255);}
        else if(op=="G") {command>>g_cfg.relay_enabled>>g_cfg.super_node>>nbsvc.available;}
        else if(op=="N") {std::string json;std::getline(command,json);JsonDocument doc;if(!deserializeJson(doc,json))incomingCellularFirmware(doc);}
        else if(op=="F") {
            LoraP2P::RxFrame frame{};unsigned hop_src,hop_dst,origin,dest,ttl,type;
            command>>hop_src>>hop_dst>>origin>>dest>>ttl>>type>>source>>hex;
            frame.hop_src=hop_src;frame.hop_dst=hop_dst;frame.origin_id=origin;frame.dest_id=dest;frame.ttl=ttl;frame.frame_type=type;
            auto uid=fromHex(source),bytes=fromHex(hex);
            if(uid.size()==6 && bytes.size()<=sizeof(frame.payload)) {
                memcpy(frame.identity.uid,uid.data(),6);memcpy(frame.payload,bytes.data(),bytes.size());frame.payload_length=bytes.size();
                handleFirmwareNetworkFrame(frame);
            }
        }
        else if(op=="S") {
            std::cout<<"S "<<fwnet::firmwareOnly()<<' '<<fwbcast::missing()<<' '<<fwnet::serving()<<' '<<fwnet::cellularContact()<<'\n';
        }
        std::cout<<"END\n"<<std::flush;
    }
}
