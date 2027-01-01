// Receptor común, fuentes verificadas y reserva renovable de radio.
#include "firmware_network.h"
#include "fwbcast.h"
#include "fwota.h"
#include "../../shared/diagnostic_log.h"
#include <Arduino.h>
#include <ArduinoJson.h>
#include <LittleFS.h>
#include <esp_timer.h>
#include <mbedtls/md.h>
#include <algorithm>

namespace fwnet {
namespace {
Hooks hooks_;
bool secured_=false, authorized_=false, complete_=false, running_=false;
uint8_t key_[16]={}, deployment_[6]={}, own_[6]={}, address_=0;
uint8_t source_[6]={}, source_origin_=0, flags_=0;
uint32_t xfer_=0,size_=0,auth_until_=0,auth_mono_=0,serial_=0;
uint8_t sha_[32]={}, last_tag_[16]={};
uint32_t budget_ms_=36000;
uint8_t reply_path_[16]={},reply_count_=0;
Lease lease_;
uint32_t serve_id_=0,serve_expires_=0,serve_next_=0,reported_id_=0;
int64_t report_due_us_=0,drain_until_us_=0,contact_until_us_=0;
uint16_t serve_index_=0,serve_end_=0;
uint8_t serve_path_[16]={},serve_count_=0;
uint32_t reserve_id_=0,reserve_expires_=0,loss_due_=0;
uint8_t reserve_path_[16]={},reserve_count_=0;
bool restoring_=false,loss_pending_=false;
bool announce_route_=false;
uint8_t loss_state_=CAPACITY;

uint32_t epoch() { return hooks_.epoch ? hooks_.epoch() : 0; }
size_t freeSlots() { return hooks_.freeSlots ? hooks_.freeSlots() : 0; }
bool mac(const uint8_t* body,size_t length,uint8_t* tag) {
    if (!secured_) return false;
    uint8_t input[sizeof("ModuLinkr firmware network v1")-1+6+kMaxWire],digest[32];
    const size_t domain=strlen(kDomain);
    if (length>kMaxWire) return false;
    memcpy(input,kDomain,domain); memcpy(input+domain,deployment_,6);
    memcpy(input+domain+6,body,length);
    const auto* info=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!info || mbedtls_md_hmac(info,key_,16,input,domain+6+length,digest)!=0) return false;
    memcpy(tag,digest,kTag); return true;
}
void hex(const uint8_t* bytes,size_t count,char* out) {
    constexpr const char* digits="0123456789abcdef";
    for (size_t i=0;i<count;++i) { out[2*i]=digits[bytes[i]>>4]; out[2*i+1]=digits[bytes[i]&15]; }
    out[2*count]=0;
}
bool unhex(const char* text,uint8_t* out,size_t count) {
    if (!text || strlen(text)!=2*count) return false;
    auto digit=[](char c)->int { return c>='0'&&c<='9' ? c-'0' : c>='a'&&c<='f' ? c-'a'+10 : -1; };
    for (size_t i=0;i<count;++i) {
        int a=digit(text[2*i]),b=digit(text[2*i+1]); if(a<0||b<0)return false;
        out[i]=uint8_t(16*a+b);
    }
    return true;
}
bool save() {
    JsonDocument doc;
    doc["serial"]=serial_; doc["xfer"]=xfer_; doc["size"]=size_; doc["until"]=auth_until_;
    doc["source_origin"]=source_origin_; doc["flags"]=flags_; doc["authorized"]=authorized_;
    doc["token"]=lease_.token; doc["end"]=lease_.window_end; doc["lease_until"]=lease_.expires;
    doc["prepared"]=lease_.prepared; doc["active"]=lease_.active; doc["broken"]=lease_.broken;
    doc["reserve_id"]=reserve_id_;doc["reserve_expires"]=reserve_expires_;
    char text[65]; hex(sha_,32,text); doc["sha"]=text;
    hex(source_,6,text); doc["source"]=text; hex(last_tag_,16,text); doc["tag"]=text;
    hex(deployment_,6,text); doc["deployment"]=text; hex(own_,6,text); doc["uid"]=text;
    auto path=doc["path"].to<JsonArray>();
    for(uint8_t i=0;i<reply_count_;++i) path.add(reply_path_[i]);
    auto reservation_path=doc["reserve_path"].to<JsonArray>();
    for(uint8_t i=0;i<reserve_count_;++i)reservation_path.add(reserve_path_[i]);
    File file=LittleFS.open("/firmware-network.tmp","w");
    if(!file)return false;
    const size_t expected=measureJson(doc),written=serializeJson(doc,file); file.close();
    return written==expected && LittleFS.rename("/firmware-network.tmp","/firmware-network.json");
}
bool authValid() {
    const auto now=epoch();
    return authorized_ && now && now<auth_until_ && int32_t(auth_mono_-millis())>0 &&
        (!(flags_&2) || lease_.valid(now,millis()));
}
bool emit(uint8_t op,uint32_t id,uint32_t expires,const uint8_t* path,uint8_t count,
          const uint8_t* body,size_t length) {
    uint8_t wire[kMaxWire];
    const size_t n=encode(wire,sizeof(wire),op|0x80,id,expires,own_,path,count,body,length,mac);
    return n && hooks_.emit && hooks_.emit(wire,n);
}
void response(const Message& m,uint8_t state,const uint8_t* extra=nullptr,size_t length=0) {
    uint8_t path[16],body[128];
    if(length+1>sizeof(body))return;
    for(uint8_t i=0;i<m.count;++i)path[i]=m.path[m.count-1-i];
    body[0]=state; if(length)memcpy(body+1,extra,length);
    emit(m.op,m.id,m.expires,path,m.count,body,length+1);
}
void scheduleDrain() {
    // El desfase solo se aplica al liberar la reserva, incluso si millis() vuelve a cero.
    drain_until_us_=esp_timer_get_time()+int64_t(address_)*37000;
}
void breakLease(uint32_t now,uint8_t cause=255) {
    lease_.release(); lease_.broken=true; serve_id_=0;
    restoring_=false;loss_pending_=true;loss_due_=now;
    loss_state_=cause!=255 ? cause : hooks_.storageOk && !hooks_.storageOk() ? STORAGE_ERROR : freeSlots()<=4 ? CAPACITY : EXPIRED;
    scheduleDrain();
    save();
    diag::log("WARNING","node.firmware_network","firmware_network.reservation_lost",
        "free_slots=%u",static_cast<unsigned>(freeSlots()));
}
}

void begin(bool secured,const uint8_t key[16],const uint8_t deployment[6],
           const uint8_t own[6],uint8_t address,Hooks hooks) {
    hooks_=hooks; secured_=secured && key && deployment && own; address_=address;
    drain_until_us_=contact_until_us_=report_due_us_=0;
    reported_id_=0;
    if(!secured_)return;
    memcpy(key_,key,16); memcpy(deployment_,deployment,6); memcpy(own_,own,6);
    authorized_=false; lease_=Lease{}; serial_=0; reply_count_=0; serve_id_=0;
    reserve_count_=0;reserve_id_=0;restoring_=false;loss_pending_=false;announce_route_=false;
    File file=LittleFS.open("/firmware-network.json","r");
    if(!file) { save(); return; }
    JsonDocument doc; const bool ok=deserializeJson(doc,file)==DeserializationError::Ok; file.close();
    uint8_t saved_deployment[6],saved_uid[6];
    if(!ok || !unhex(doc["deployment"]|"",saved_deployment,6) || memcmp(saved_deployment,deployment_,6) ||
       !unhex(doc["uid"]|"",saved_uid,6) || memcmp(saved_uid,own_,6))return;
    serial_=doc["serial"]|0u;
    if(!unhex(doc["tag"]|"",last_tag_,16))return;
    xfer_=doc["xfer"]|0u; size_=doc["size"]|0u; auth_until_=doc["until"]|0u;
    flags_=doc["flags"]|0; source_origin_=doc["source_origin"]|0;
    if(!unhex(doc["sha"]|"",sha_,32) || !unhex(doc["source"]|"",source_,6))return;
    JsonArrayConst path=doc["path"];
    if(path.size()>16)return;
    reply_count_=path.size();
    for(uint8_t i=0;i<reply_count_;++i)reply_path_[i]=path[i].as<uint8_t>();
    if(reply_count_ && !pathValid(reply_path_,reply_count_)){reply_count_=0;return;}
    // El envío requiere autorización nueva. Una reserva persistida conserva
    // el silencio hasta comprobar UTC, con un tope monotónico desde el arranque.
    lease_.token=doc["token"]|0u; lease_.window_end=doc["end"]|0u;
    lease_.broken=doc["broken"]|false;
    lease_.expires=doc["lease_until"]|0u;
    reserve_id_=doc["reserve_id"]|0u;reserve_expires_=doc["reserve_expires"]|0u;
    JsonArrayConst reservation_path=doc["reserve_path"];
    if(reservation_path.size()<=16) {
        reserve_count_=reservation_path.size();
        for(uint8_t i=0;i<reserve_count_;++i)reserve_path_[i]=reservation_path[i].as<uint8_t>();
        if(reserve_count_ && !pathValid(reserve_path_,reserve_count_))reserve_count_=0;
    }
    if((doc["active"]|false) && !lease_.broken && lease_.expires && lease_.window_end && reserve_count_) {
        lease_.active=true;lease_.prepared=true;lease_.monotonic_end=millis()+kMaxLease*1000;
        restoring_=true;
    }
}

bool authenticate(const uint8_t* wire,size_t length,Message& message) {
    return decode(wire,length,mac,message);
}

bool control(const uint8_t* wire,size_t length,bool cellular) {
    Message m;
    if(!authenticate(wire,length,m) || (m.op&0x80) || memcmp(m.uid,own_,6) ||
       m.path[m.count-1]!=address_)return false;
    const uint32_t now=epoch();
    if(!now || m.expires<=now || m.expires-now>kMaxLease)return false;
    const bool mutating=m.op==PROBE || m.op==AUTHORIZE || m.op==INSTALL || m.op==SERVE ||
        m.op==RESERVE_PREPARE || m.op==RESERVE_ACTIVATE || m.op==RESERVE_RELEASE || m.op==CANCEL;
    if(mutating && (m.id<serial_ || (m.id==serial_ && memcmp(m.tag,last_tag_,16))))return false;
    if(mutating && m.id>serial_) {
        serial_=m.id; memcpy(last_tag_,m.tag,16);
        if(!save()) {
            authorized_=false;
            if(lease_.active)breakLease(millis(),STORAGE_ERROR);
            else lease_.release();
            response(m,STORAGE_ERROR);return true;
        }
    }
    if(m.op==PROBE) {
        uint8_t path[16];
        for(uint8_t i=0;i<m.count;++i)path[i]=m.path[m.count-1-i];
        replyRoute(path,m.count);
        uint8_t caps[4]={1,7,uint8_t(std::min(size_t(255),freeSlots())),uint8_t(lease_.broken)};
        response(m,ACCEPTED,caps,sizeof(caps)); return true;
    }
    if(m.op==AUTHORIZE) {
        if(m.length>=52 && xfer_==u32(m.body) && !memcmp(sha_,m.body+8,32)) {
            uint8_t path[16];
            for(uint8_t i=0;i<m.count;++i)path[i]=m.path[m.count-1-i];
            replyRoute(path,m.count);
        }
        if(m.length<52 || m.length>84 || serving() || (hooks_.busy && hooks_.busy())) {
            response(m,BUSY); return true;
        }
        const uint32_t xfer=u32(m.body),size=u32(m.body+4);
        if(!xfer || !size || size>fwota::kMaxImageBytes || !m.body[46] || m.body[47]&0xf8 ||
           ((m.body[47]&4) && (!(m.body[47]&2) || !lease_.valid(now,millis()))) ||
           !u32(m.body+48) || u32(m.body+48)>3600000) {
            response(m,INVALID); return true;
        }
        complete_=fwota::selectSource(size,m.body+8); running_=complete_&&fwota::sourceRunning();
        if(!complete_ && fwbcast::onOffer(xfer,size,m.body+8,nullptr,128,10)!=fwbcast::Offer::ACCEPTED) {
            response(m,NO_IMAGE); return true;
        }
        xfer_=xfer; size_=size; memcpy(sha_,m.body+8,32); memcpy(source_,m.body+40,6);
        source_origin_=m.body[46]; flags_=m.body[47]; auth_until_=m.expires;
        budget_ms_=u32(m.body+48);
        auth_mono_=millis()+(m.expires-now)*1000; authorized_=true;
        reply_count_=m.count;
        for(uint8_t i=0;i<m.count;++i)reply_path_[i]=m.path[m.count-1-i];
        if(!save()){authorized_=false;response(m,STORAGE_ERROR);return true;}
        if(complete_ && !running_ && !fwota::adoptCompleted(xfer_,size_,sha_)) {
            complete_=false; response(m,NO_IMAGE); return true;
        }
        if(running_ && (flags_&1))fwota::record(xfer_,sha_,fwota::Phase::BOOT,fwota::Cause::CONFIRMED);
        uint8_t status[2]={uint8_t(complete_),uint8_t(running_)};
        response(m,ACCEPTED,status,sizeof(status));return true;
    }
    if(m.op==RESERVE_PREPARE || m.op==RESERVE_ACTIVATE) {
        if(hooks_.storageOk && !hooks_.storageOk()){response(m,STORAGE_ERROR);return true;}
        // El noveno byte exige la pausa de muestreo antes de confirmar la reserva.
        if(m.length!=9 || m.body[8]!=1){response(m,INVALID);return true;}
        if(hooks_.busy && hooks_.busy()){response(m,BUSY);return true;}
        const uint32_t token=u32(m.body),end=u32(m.body+4);
        bool ok=m.op==RESERVE_PREPARE
            ? lease_.prepare(token,end,m.expires,now,freeSlots())
            : token==lease_.token && end==lease_.window_end && lease_.activate(token,m.expires,now,millis(),freeSlots());
        if(!ok){response(m,freeSlots()<=4 || lease_.broken ? CAPACITY : INVALID);return true;}
        if(m.op==RESERVE_ACTIVATE) {
            reserve_id_=m.id;reserve_expires_=m.expires;reserve_count_=m.count;
            for(uint8_t i=0;i<m.count;++i)reserve_path_[i]=m.path[m.count-1-i];
            restoring_=false;loss_pending_=false;
        }
        if(!save()){lease_.release();response(m,STORAGE_ERROR);return true;}
        response(m,ACCEPTED);return true;
    }
    if(m.op==RESERVE_RELEASE) {
        if(m.length!=4){response(m,INVALID);return true;}
        if(u32(m.body)==lease_.token){lease_.release();serve_id_=0;restoring_=false;loss_pending_=false;scheduleDrain();}
        response(m,save()?ACCEPTED:STORAGE_ERROR);return true;
    }
    if(m.op==REPORT_ACK) {
        if(m.length!=8){response(m,INVALID);return true;}
        if(fwota::acknowledge(u32(m.body),u32(m.body+4)))contact_until_us_=esp_timer_get_time()+120000000;
        if(u32(m.body)==fwota::report().id && u32(m.body+4)==fwota::report().xfer)announce_route_=false;
        response(m,ACCEPTED);return true;
    }
    if(m.op==CANCEL) {
        if(m.length!=4){response(m,INVALID);return true;}
        if(u32(m.body)==xfer_){authorized_=false;serve_id_=0;lease_.release();}
        response(m,save()?ACCEPTED:STORAGE_ERROR);return true;
    }
    if(!authValid() || m.length<4 || u32(m.body)!=xfer_){response(m,EXPIRED);return true;}
    if(m.op==ORIGINAL) {
        bool ok=cellular && m.count==1 && m.length>6;
        if(ok && complete_) {
            const uint32_t offset=uint32_t(u16(m.body+4))*160;
            uint8_t stored[160];
            ok=offset<size_ && m.length-6==std::min(uint32_t(160),size_-offset) &&
                fwota::readSource(offset,stored,m.length-6) && !memcmp(stored,m.body+6,m.length-6);
            response(m,ok?ACCEPTED:INVALID);return true;
        }
        ok=ok && fwbcast::onOriginal(sha_,u16(m.body+4),m.body+6,m.length-6);
        uint8_t checkpoint;
        if(ok)ok=fwbcast::checkpointMap(u16(m.body+4)/8,&checkpoint,1);
        if(ok && fwbcast::complete())complete_=fwota::selectSource(size_,sha_);
        response(m,ok?ACCEPTED:INVALID);return true;
    }
    if(m.op==MAP) {
        if(m.length!=5){response(m,INVALID);return true;}
        const uint16_t total=(size_+159)/160;
        const size_t bytes=(total+7)/8,offset=size_t(m.body[4])*kMapPage;
        if(offset>=bytes){response(m,INVALID);return true;}
        const size_t count=std::min(kMapPage,bytes-offset);
        uint8_t body[8+kMapPage];put32(body,xfer_);put16(body+4,total);
        body[6]=m.body[4];body[7]=(bytes+kMapPage-1)/kMapPage;
        if(complete_) {
            memset(body+8,255,count);
            if(offset+count==bytes && total%8)body[7+count]=(1u<<(total%8))-1;
        } else if(!fwbcast::checkpointMap(offset,body+8,count)){response(m,STORAGE_ERROR);return true;}
        if(!complete_ && fwbcast::complete())complete_=fwota::selectSource(size_,sha_);
        response(m,ACCEPTED,body,8+count);return true;
    }
    if(m.op==SERVE) {
        if(m.length!=8 || !complete_ || !fwota::selectSource(size_,sha_)){response(m,NO_IMAGE);return true;}
        const uint16_t first=u16(m.body+4),count=u16(m.body+6),total=(size_+159)/160;
        if(!count || count>16 || first>=total || count>total-first){response(m,INVALID);return true;}
        if(serve_id_ && serve_id_!=m.id){response(m,BUSY);return true;}
        if(!serve_id_) {
            serve_id_=m.id;serve_expires_=m.expires;serve_index_=first;serve_end_=first+count;
            serve_count_=m.count;
            for(uint8_t i=0;i<m.count;++i)serve_path_[i]=m.path[m.count-1-i];
            serve_next_=millis();
        }
        // La confirmación llega al cerrar el rango, no al encolarlo.
        return true;
    }
    if(m.op==INSTALL) {
        if(m.length!=36 || !(flags_&1) || memcmp(m.body+4,sha_,32) ||
           auth_until_-now<300 || serving() || !complete_ || running_) {response(m,INVALID);return true;}
        response(m,ACCEPTED);
        if(hooks_.install)hooks_.install(xfer_,sha_);
        return true;
    }
    response(m,INVALID);return true;
}

bool receive(const uint8_t source[6],uint32_t xfer,uint16_t index,const uint8_t* bytes,size_t length) {
    if(!authValid() || complete_ || xfer!=xfer_ || !source || memcmp(source,source_,6))return false;
    const bool ok=fwbcast::onOriginal(sha_,index,bytes,length);
    if(ok && fwbcast::complete())complete_=fwota::selectSource(size_,sha_);
    return ok;
}
bool serving(){return serve_id_!=0;}
uint32_t airtimeLimit(){return budget_ms_;}
bool transferActive(){return authValid();}
bool firmwareOnly(){return (restoring_ && lease_.active && int32_t(lease_.monotonic_end-millis())>0 && freeSlots()>4) ||
    lease_.valid(epoch(),millis()) || esp_timer_get_time()<drain_until_us_;}
bool cellularContact(){return esp_timer_get_time()<contact_until_us_;}

void replyRoute(const uint8_t* path,uint8_t count) {
    if(!secured_ || !xfer_ || !pathValid(path,count) || path[0]!=address_ ||
       (reply_count_==count && !memcmp(reply_path_,path,count)))return;
    reply_count_=count;memcpy(reply_path_,path,count);
    if(!save())return;
    const auto& report=fwota::report();
    if(!report.id || report.xfer!=xfer_ || report.phase==fwota::Phase::RECEIVE) {
        fwbcast::closeBlock();
        fwota::record(xfer_,sha_,fwota::Phase::RECEIVE,fwota::Cause::RECEIVE_IDLE,
            fwbcast::missing(),fwbcast::totalFrags());
    }
    announce_route_=true;report_due_us_=0;
}

void tick(uint32_t now) {
    if(!secured_)return;
    if(lease_.active && hooks_.storageOk && !hooks_.storageOk())breakLease(now);
    if(restoring_) {
        if(freeSlots()<=4 || int32_t(lease_.monotonic_end-now)<=0)breakLease(now);
        else if(epoch()) {
            if(epoch()>=lease_.expires || epoch()>=lease_.window_end)breakLease(now);
            else {lease_.monotonic_end=now+(lease_.expires-epoch())*1000;restoring_=false;}
        }
    }
    if(!restoring_ && lease_.tick(epoch(),now,freeSlots()))breakLease(now);
    if(loss_pending_ && epoch() && reserve_id_ && reserve_count_ && reserve_expires_>epoch() && int32_t(now-loss_due_)>=0) {
        emit(RESERVE_ACTIVATE,reserve_id_,reserve_expires_,reserve_path_,reserve_count_,&loss_state_,1);
        loss_due_=now+5000;
    }
    if(serve_id_) {
        if(!authValid() || epoch()>=serve_expires_){serve_id_=0;return;}
        if(int32_t(now-serve_next_)>=0) {
            uint8_t bytes[160]; const uint32_t offset=uint32_t(serve_index_)*160;
            const size_t length=std::min(uint32_t(160),size_-offset);
            if(!fwota::readSource(offset,bytes,length)){serve_id_=0;return;}
            // authValid exige una reserva vigente cuando se ha autorizado el modo exclusivo.
            const bool fast=(flags_&6)==6;
            if(hooks_.data && hooks_.data(xfer_,serve_index_,bytes,length,fast)) {
                ++serve_index_;serve_next_=fast ? now : now+1000;
                if(serve_index_>=serve_end_) {
                    const uint8_t accepted=ACCEPTED;
                    emit(SERVE,serve_id_,serve_expires_,serve_path_,serve_count_,&accepted,1);
                    serve_id_=0;
                }
            }
        }
    }
    const auto& report=fwota::report();
    if((report.pending || announce_route_) && report.xfer==xfer_ && reply_count_ && epoch() &&
       (report.id!=reported_id_ || esp_timer_get_time()>=report_due_us_)) {
        uint8_t body[47];body[0]=ACCEPTED;put32(body+1,report.id);put32(body+5,report.xfer);
        body[9]=uint8_t(report.phase);body[10]=uint8_t(report.cause);
        put16(body+11,report.missing);put16(body+13,report.total);memcpy(body+15,report.sha,32);
        if(emit(REPORT,report.id,epoch()+kMaxLease,reply_path_,reply_count_,body,sizeof(body))) {
            reported_id_=report.id;
            report_due_us_=esp_timer_get_time()+30000000;
        }
    }
}
}
