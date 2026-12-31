// Coordinación autenticada de firmware y reserva de radio.
#pragma once
#include "../../shared/firmware_network_wire.h"

namespace fwnet {
struct Hooks {
    uint32_t (*epoch)()=nullptr;
    size_t (*freeSlots)()=nullptr;
    bool (*busy)()=nullptr;
    bool (*storageOk)()=nullptr;
    bool (*emit)(const uint8_t*,size_t)=nullptr;
    bool (*data)(uint32_t,uint16_t,const uint8_t*,size_t,bool)=nullptr;
    void (*install)(uint32_t,const uint8_t*)=nullptr;
};
void begin(bool secured,const uint8_t key[16],const uint8_t deployment[6],
           const uint8_t own[6],uint8_t address,Hooks hooks);
bool authenticate(const uint8_t* wire,size_t length,Message& message);
bool control(const uint8_t* wire,size_t length,bool cellular=false);
bool receive(const uint8_t source[6],uint32_t xfer,uint16_t index,const uint8_t* bytes,size_t length);
void tick(uint32_t now);
bool firmwareOnly();
bool transferActive();
bool cellularContact();
bool serving();
uint32_t airtimeLimit();
void replyRoute(const uint8_t* path,uint8_t count);
}
