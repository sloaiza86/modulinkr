// Identidad física, sesiones persistidas y conflictos de direccionamiento.
#pragma once
#include <Arduino.h>

namespace replacement { struct Binding; }

namespace deviceid {
struct Stamp {
    uint8_t uid[6] = {};
    uint32_t boot = 0;
    uint8_t catalog[8] = {};
};
bool begin();
bool ready();
bool renewSession();
void configure(uint8_t id, const char* deployment, const uint8_t* verified_root = nullptr);
inline uint8_t& currentAddress() { static uint8_t value=0; return value; }
inline Stamp& currentStamp() { static Stamp value; return value; }
inline uint8_t address() { return currentAddress(); }
inline Stamp own() { return currentStamp(); }
void setCatalog(const uint8_t* data, size_t len);
// Estas operaciones son del propietario del bucle de radio.
bool loadReplacementBindings(const uint8_t* deployment);
enum class ReplacementBindingState : uint8_t { Existing, Missing, Unavailable };
bool replacementBindingsAvailable();
ReplacementBindingState lookupReplacementBinding(uint8_t origin, replacement::Binding& binding);
// Sólo se llama desde un aprovisionador que ya acreditó al titular y su generación.
bool provisionReplacementBinding(const replacement::Binding& binding);
bool replaceBinding(const replacement::Binding& expected, const replacement::Binding& next);
bool observe(uint8_t id, const uint8_t* uid, uint32_t boot);
bool blocked(uint8_t id);
bool peer(uint8_t id, Stamp& stamp);
bool nextNonce(uint8_t* uid, uint32_t& boot, uint32_t& counter);
bool deployment(uint8_t* uid);
bool gateway(uint8_t* uid);
void text(const uint8_t* data, size_t len, char* out);
bool parse(const char* text, size_t len, uint8_t* out);
}
