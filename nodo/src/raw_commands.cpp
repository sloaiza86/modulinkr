#include "raw_commands.h"
#include <LittleFS.h>
namespace rawmodbus {
namespace {
Result last;
bool available=false;
bool save(const Result& r){
    uint8_t bytes[kMaxTransfer];const size_t n=encodeResult(bytes,r);
    File f=LittleFS.open("/raw-command.tmp","w");if(!f)return false;
    const size_t written=f.write(bytes,n);f.flush();f.close();
    if(written!=n||!LittleFS.rename("/raw-command.tmp","/raw-command.bin"))return false;
    last=r;return true;
}
}
uint32_t signature(const cfg::Config& config){
    uint8_t bytes[7+cfg::kMaxDevices];put32(bytes,config.baudrate);bytes[4]=config.parity;bytes[5]=config.stopbits;bytes[6]=config.n_devices;
    for(uint8_t i=0;i<config.n_devices;++i)bytes[7+i]=config.devices[i].slave_id;
    const uint32_t value=hash(bytes,7+config.n_devices);return value?value:1;
}
void begin(){
    last=Result{};available=true;if(!LittleFS.exists("/raw-command.bin"))return;
    File f=LittleFS.open("/raw-command.bin","r");uint8_t bytes[kMaxTransfer];
    if(!f||f.size()>sizeof(bytes)){available=false;return;}
    const size_t size=f.size(),got=f.read(bytes,size);f.close();
    if(got!=size||!decodeResult(bytes,size,last)){available=false;return;}
    if(last.state==0)last.state=8;
}
bool lookup(uint32_t id, uint32_t fingerprint, Result& result) {
    result = Result{};
    result.id = id;
    result.fingerprint = fingerprint;
    if (!available) result.state = 9;
    else if (id < last.id) result.state = 8;
    else if (id != last.id) return false;
    else if (fingerprint != last.fingerprint) result.state = 4;
    else result = last;
    return true;
}
Result execute(const uint8_t* body,size_t length,const cfg::Config& config,ModbusRTU& bus,uint32_t epoch,bool busy){
    Result r;r.fingerprint=hash(body,length);if(length>=4)r.id=u32(body);
    Request q;if(!decode(body,length,q))return r;
    if(lookup(q.id,r.fingerprint,r))return r;
    if(!epoch||epoch>q.expires||q.expires-epoch>600){r.state=2;return r;}
    if(busy){r.state=6;return r;}
    if(signature(config)!=q.signature){r.state=5;return r;}
    r.state=0;if(!save(r)){r.state=9;return r;}
    const auto status=bus.exchangeRaw(q.frame,q.length,r.response,r.length,r.elapsed);
    r.bus=static_cast<uint8_t>(status);r.state=status==ModbusRTU::Status::OK?1:status==ModbusRTU::Status::EXCEPTION?7:8;
    if(!save(r)){r.state=8;last=r;}return r;
}
}
