// Contrato RAW y reconstrucción acotada de sus fragmentos.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
namespace rawmodbus {
constexpr size_t kMaxAdu=256, kChunk=128, kMaxTransfer=272;
inline uint16_t u16(const uint8_t* p){return uint16_t(p[0])|uint16_t(p[1])<<8;}
inline uint32_t u32(const uint8_t* p){return uint32_t(u16(p))|uint32_t(u16(p+2))<<16;}
inline void put16(uint8_t* p,uint16_t v){p[0]=v;p[1]=v>>8;}
inline void put32(uint8_t* p,uint32_t v){put16(p,v);put16(p+2,v>>16);}
inline uint32_t hash(const uint8_t* p,size_t n){uint32_t h=2166136261u;for(size_t i=0;i<n;++i)h=(h^p[i])*16777619u;return h;}
inline uint16_t crc(const uint8_t* p,size_t n){uint16_t c=0xffff;for(size_t i=0;i<n;++i){c^=p[i];for(int b=0;b<8;++b)c=(c>>1)^((c&1)?0xa001:0);}return c;}
inline bool validFrame(const uint8_t* p,size_t n){
    if(!p||n<4||n>kMaxAdu||!p[0]||p[0]>247||!p[1]||p[1]>127||crc(p,n-2)!=u16(p+n-2))return false;
    const uint8_t fn=p[1];
    if(fn<=6||fn==15||fn==16){
        if(n<8)return false;
        const uint32_t address=uint16_t(p[2])<<8|p[3]; uint16_t count=uint16_t(p[4])<<8|p[5];
        if(fn<=4){if(n!=8||!count||count>(fn<3?2000:125))return false;}
        else if(fn<=6){if(n!=8||(fn==5&&count&&count!=0xff00))return false;count=1;}
        else{const size_t bytes=fn==15?(count+7)/8:count*2;if(!count||count>(fn==15?1968:123)||n!=bytes+9||p[6]!=bytes)return false;if(fn==15&&count%8&&p[n-3]>>(count%8))return false;}
        if(address+count>65536)return false;
    }return true;
}
struct Request{uint32_t id=0,expires=0,signature=0;uint16_t length=0;const uint8_t* frame=nullptr;};
inline bool decode(const uint8_t* p,size_t n,Request& q){
    if(!p||n<18||n>270)return false;
    q.id=u32(p);q.expires=u32(p+4);q.signature=u32(p+8);q.length=u16(p+12);q.frame=p+14;
    return q.id&&q.signature&&n==14u+q.length&&validFrame(q.frame,q.length);
}
struct Result{uint32_t id=0,fingerprint=0,elapsed=0;uint8_t state=4,bus=0;uint16_t length=0;uint8_t response[kMaxAdu]={};};
struct Query {
    uint32_t id, fingerprint, expires;
    uint16_t total;
    uint8_t ticket;
    bool status_only;
    uint32_t result_hash;
    uint8_t result_mask;
};
inline bool decodeQuery(const uint8_t* p, size_t length, uint32_t now, Query& query) {
    if (!p || length != 21 || !now) return false;
    query = {u32(p), u32(p + 4), u32(p + 8), u16(p + 12), p[14], p[15] == 1,
             u32(p + 16), p[20]};
    if (!query.id || !query.ticket || !query.expires || query.total < 18 || query.total > 270 ||
        p[15] > 1 || query.result_mask > 7) return false;
    if (now > query.expires) return query.status_only && now - query.expires <= 30;
    return query.expires - now <= 600;
}
inline size_t encodeResult(uint8_t* p,const Result& r){put32(p,r.id);put32(p+4,r.fingerprint);p[8]=r.state;p[9]=r.bus;put32(p+10,r.elapsed);put16(p+14,r.length);memcpy(p+16,r.response,r.length);return 16+r.length;}
inline bool decodeResult(const uint8_t* p,size_t n,Result& r){
    if(n<16||n>kMaxTransfer||!u32(p)||p[8]>9||p[9]>6||u16(p+14)!=n-16)return false;
    r.id=u32(p);r.fingerprint=u32(p+4);r.state=p[8];r.bus=p[9];r.elapsed=u32(p+10);r.length=u16(p+14);memcpy(r.response,p+16,r.length);return true;
}
inline size_t fragment(uint8_t* out,uint32_t id,const uint8_t* body,size_t n,size_t offset){
    if(!n||n>kMaxTransfer||offset>=n||offset%kChunk)return 0;
    const size_t bytes=n-offset<kChunk?n-offset:kChunk;
    put32(out,id);put32(out+4,hash(body,n));put16(out+8,n);put16(out+10,offset);memcpy(out+12,body+offset,bytes);return 12+bytes;
}
struct Assembly{
    uint32_t id=0,checksum=0;uint16_t length=0;uint8_t mask=0;uint8_t data[kMaxTransfer]={};
    bool accept(const uint8_t* p,size_t n){
        if(n<13||n>12+kChunk)return false;
        const uint16_t total=u16(p+8),offset=u16(p+10);
        if(!u32(p)||!total||total>kMaxTransfer||offset>=total||offset%kChunk||n-12!=(total-offset<kChunk?total-offset:kChunk))return false;
        if(id!=u32(p)||checksum!=u32(p+4)||length!=total){id=u32(p);checksum=u32(p+4);length=total;mask=0;}
        const uint8_t bit=1u<<(offset/kChunk);
        if((mask&bit)&&memcmp(data+offset,p+12,n-12)){mask=0;return false;}
        memcpy(data+offset,p+12,n-12);mask|=bit;
        if (mask != (1u << ((total + kChunk - 1) / kChunk)) - 1) return false;
        if (hash(data, length) == checksum) return true;
        mask = 0;
        return false;
    }
};
}
