// Contrato binario de control y reserva, independiente del transporte.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace fwnet {
constexpr uint8_t kControl = 0x32, kData = 0x33, kResult = 0x34;
constexpr size_t kPrefix = 17, kTag = 16, kMaxPath = 16, kMaxWire = 224;
constexpr size_t kMapPage = 96;
constexpr uint32_t kMaxLease = 600;
constexpr const char* kDomain = "ModuLinkr firmware network v1";
enum Op : uint8_t { PROBE, AUTHORIZE, ORIGINAL, MAP, INSTALL, REPORT_ACK, SERVE,
    RESERVE_PREPARE, RESERVE_ACTIVATE, RESERVE_RELEASE, CANCEL, REPORT };
enum State : uint8_t { ACCEPTED, INVALID, BUSY, STORAGE_ERROR, NO_IMAGE, CAPACITY, EXPIRED };
using Mac = bool (*)(const uint8_t*, size_t, uint8_t*);
inline uint32_t u32(const uint8_t* p) {
    return uint32_t(p[0]) | uint32_t(p[1])<<8 | uint32_t(p[2])<<16 | uint32_t(p[3])<<24;
}
inline uint16_t u16(const uint8_t* p) { return uint16_t(p[0]) | uint16_t(p[1])<<8; }
inline void put32(uint8_t* p, uint32_t n) { for (uint8_t i=0;i<4;++i) p[i]=uint8_t(n>>(8*i)); }
inline void put16(uint8_t* p, uint16_t n) { p[0]=uint8_t(n); p[1]=uint8_t(n>>8); }
inline bool pathValid(const uint8_t* path, size_t count) {
    if (!path || !count || count>kMaxPath) return false;
    for (size_t i=0;i<count;++i) {
        if (!path[i]) return false;
        for (size_t j=0;j<i;++j) if (path[i]==path[j]) return false;
        if (path[i]==255 && i!=0 && i!=count-1) return false;
    }
    return true;
}
struct Message {
    uint8_t op=0, count=0;
    uint32_t id=0, expires=0;
    const uint8_t *uid=nullptr, *path=nullptr, *body=nullptr, *tag=nullptr;
    size_t length=0;
};
inline bool decode(const uint8_t* p, size_t n, Mac mac, Message& m) {
    if (!p || !mac || n<kPrefix+1+kTag || n>kMaxWire || p[0]!=1 ||
        (p[1]&0x7f)>REPORT || !u32(p+2) || !u32(p+6) ||
        !p[16] || p[16]>kMaxPath || n<kPrefix+p[16]+kTag ||
        !pathValid(p+kPrefix,p[16])) return false;
    uint8_t tag[kTag], difference=0, present=0;
    for (size_t i=0;i<6;++i) present|=p[10+i];
    if (!present || !mac(p,n-kTag,tag)) return false;
    for (size_t i=0;i<kTag;++i) difference|=tag[i]^p[n-kTag+i];
    if (difference) return false;
    m={p[1],p[16],u32(p+2),u32(p+6),p+10,p+kPrefix,
        p+kPrefix+p[16],p+n-kTag,n-kPrefix-p[16]-kTag};
    return true;
}
inline size_t encode(uint8_t* out, size_t capacity, uint8_t op, uint32_t id,
        uint32_t expires, const uint8_t uid[6], const uint8_t* path, uint8_t count,
        const uint8_t* body, size_t length, Mac mac) {
    const size_t n=kPrefix+count+length+kTag;
    if (!out || !uid || !mac || !id || !expires || (op&0x7f)>REPORT ||
        !pathValid(path,count) || n>capacity || n>kMaxWire || (length && !body)) return 0;
    out[0]=1; out[1]=op; put32(out+2,id); put32(out+6,expires);
    memcpy(out+10,uid,6); out[16]=count; memcpy(out+kPrefix,path,count);
    if (length) memcpy(out+kPrefix+count,body,length);
    return mac(out,n-kTag,out+n-kTag) ? n : 0;
}
struct Lease {
    uint32_t token=0, window_end=0, expires=0, monotonic_end=0;
    bool prepared=false, active=false, broken=false;
    bool valid(uint32_t epoch, uint32_t ms) const {
        return active && !broken && epoch && epoch<expires && epoch<window_end &&
            int32_t(monotonic_end-ms)>0;
    }
    bool prepare(uint32_t id, uint32_t end, uint32_t until, uint32_t epoch, size_t free) {
        if (!id || !epoch || end<=epoch || until<=epoch || until>end ||
            until-epoch>kMaxLease || free<=4 || (token==id && broken)) return false;
        if (token!=id) { active=false; broken=false; }
        token=id; window_end=end; expires=until; prepared=true;
        return true;
    }
    bool activate(uint32_t id, uint32_t until, uint32_t epoch, uint32_t ms, size_t free) {
        if (!prepared || token!=id || broken || free<=4 || !epoch || until<=epoch ||
            until>window_end || until-epoch>kMaxLease) return false;
        expires=until; monotonic_end=ms+(until-epoch)*1000; active=true;
        return true;
    }
    bool tick(uint32_t epoch, uint32_t ms, size_t free) {
        if (!active) return false;
        if (free>4 && valid(epoch,ms)) return false;
        active=false; prepared=false; broken=true; return true;
    }
    void release() { active=false; prepared=false; }
};
}
