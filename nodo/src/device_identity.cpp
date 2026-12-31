// La sesión se reserva en NVS antes de emitir para evitar repetir el cifrado.
#include "device_identity.h"
#include "replacement_ticket.h"
#include <Preferences.h>
#include <mbedtls/md.h>
#include <nvs.h>
#include <cstring>
#include <limits>

namespace deviceid {
namespace {
Preferences prefs;
Stamp& self=currentStamp();
Stamp peers[256];
bool conflicts[256] = {}, valid = false;
uint8_t& id=currentAddress();
uint8_t deployment_uid[6] = {};
uint8_t root[6] = {};
uint32_t counter = 0;
portMUX_TYPE identity_mux=portMUX_INITIALIZER_UNLOCKED;
constexpr const char* kBindingNamespace = "replace-links";
constexpr uint8_t kBindingVersion = 1;
enum class SlotState : uint8_t { Absent, Bound, Unavailable };

using BindingRecord = std::array<uint8_t, 27>;
std::array<SlotState, 256> bindingSlots{};
replacement::Uid bindingDeployment{};
bool bindingLoaded{};

bool nonzero(const uint8_t* uid) {
    uint8_t value = 0;
    for (size_t i=0;i<6;++i) value |= uid[i];
    return value != 0;
}
template <std::size_t Length>
bool present(const std::array<uint8_t, Length>& bytes) {
    for (const auto value : bytes) if (value) return true;
    return false;
}

bool bindingOrigin(uint8_t origin) {
    return origin != 0 && origin != 255 && origin != id;
}

bool validBinding(const replacement::Binding& binding) {
    return bindingOrigin(binding.origin) && present(binding.uid)
        && std::memcmp(binding.uid.data(), self.uid, binding.uid.size()) != 0
        && std::memcmp(binding.uid.data(), root, binding.uid.size()) != 0
        && (binding.generation != 0 || !present(binding.operationId));
}

bool sameBinding(const replacement::Binding& first, const replacement::Binding& second) {
    return first.origin == second.origin && first.uid == second.uid
        && first.generation == second.generation && first.operationId == second.operationId;
}

void bindingKey(uint8_t origin, char (&key)[15]) {
    text(bindingDeployment.data(), bindingDeployment.size(), key);
    text(&origin, 1, key + 12);
}

BindingRecord encodeBinding(const replacement::Binding& binding) {
    BindingRecord record{};
    record[0] = kBindingVersion;
    for (size_t byte = 0; byte < sizeof(binding.generation); ++byte) {
        record[1 + byte] = static_cast<uint8_t>(binding.generation >> (8 * byte));
    }
    std::memcpy(record.data() + 5, binding.uid.data(), binding.uid.size());
    std::memcpy(record.data() + 11, binding.operationId.data(), binding.operationId.size());
    return record;
}

SlotState readBinding(nvs_handle_t handle, uint8_t origin, replacement::Binding& binding) {
    char key[15];
    bindingKey(origin, key);
    BindingRecord record{};
    size_t length = record.size();
    const auto status = nvs_get_blob(handle, key, record.data(), &length);
    if (status == ESP_ERR_NVS_NOT_FOUND) return SlotState::Absent;
    if (status != ESP_OK || length != record.size() || record[0] != kBindingVersion) {
        return SlotState::Unavailable;
    }
    replacement::Binding decoded;
    decoded.origin = origin;
    for (size_t byte = 0; byte < sizeof(decoded.generation); ++byte) {
        decoded.generation |= static_cast<uint32_t>(record[1 + byte]) << (8 * byte);
    }
    std::memcpy(decoded.uid.data(), record.data() + 5, decoded.uid.size());
    std::memcpy(decoded.operationId.data(), record.data() + 11, decoded.operationId.size());
    if (!validBinding(decoded)) return SlotState::Unavailable;
    binding = decoded;
    return SlotState::Bound;
}

void projectBinding(const replacement::Binding& binding) {
    bindingSlots[binding.origin] = SlotState::Bound;
    if (std::memcmp(peers[binding.origin].uid, binding.uid.data(), binding.uid.size()) != 0) {
        Stamp stamp;
        std::memcpy(stamp.uid, binding.uid.data(), binding.uid.size());
        peers[binding.origin] = stamp;
    }
    conflicts[binding.origin] = false;
}

void blockUnverifiedBinding(uint8_t origin) {
    bindingSlots[origin] = SlotState::Unavailable;
}

bool storeBinding(nvs_handle_t handle, const replacement::Binding& binding,
                  const replacement::Binding* previous = nullptr) {
    char key[15];
    bindingKey(binding.origin, key);
    const auto record = encodeBinding(binding);
    if (nvs_set_blob(handle, key, record.data(), record.size()) != ESP_OK
            || nvs_commit(handle) != ESP_OK) {
        replacement::Binding observed;
        const auto state = readBinding(handle, binding.origin, observed);
        const bool unchanged = previous ? state == SlotState::Bound && sameBinding(observed, *previous)
                                        : state == SlotState::Absent;
        if (!unchanged) blockUnverifiedBinding(binding.origin);
        return false;
    }
    replacement::Binding stored;
    if (readBinding(handle, binding.origin, stored) != SlotState::Bound || !sameBinding(stored, binding)) {
        blockUnverifiedBinding(binding.origin);
        return false;
    }
    projectBinding(stored);
    return true;
}

bool reserve() {
    const uint32_t previous = prefs.getUInt("boot", 0);
    if (previous == UINT32_MAX) return false;
    self.boot = previous + 1;
    counter = 0;
    return prefs.putUInt("boot", self.boot) == sizeof(uint32_t);
}
}
bool begin() {
    valid=false;
    const uint64_t mac = ESP.getEfuseMac();
    for(size_t i=0;i<6;++i) self.uid[i] = uint8_t(mac >> (8*i));
    if (!nonzero(self.uid) || !prefs.begin("identity", false)) return false;
    if (prefs.getBytesLength("root") == 6) prefs.getBytes("root", root, 6);
    std::memcpy(deployment_uid, root, sizeof(deployment_uid));
    valid = reserve();
    return valid;
}
bool ready() { return valid; }
bool renewSession() { valid=valid && reserve(); peers[id]=self; return valid; }
void configure(uint8_t address, const char* deployment, const uint8_t* verified_root) {
    id = address;
    uint8_t configured[6] = {};
    if (deployment && *deployment && parse(deployment,6,configured) && nonzero(configured)) {
        const auto* operational_root = verified_root ? verified_root : configured;
        if (verified_root && (!nonzero(operational_root) || std::memcmp(operational_root, self.uid, sizeof(root)) == 0)) {
            valid = false;
            return;
        }
        portENTER_CRITICAL(&identity_mux);
        std::memcpy(deployment_uid, configured, sizeof(deployment_uid));
        std::memcpy(root, operational_root, sizeof(root));
        portEXIT_CRITICAL(&identity_mux);
        if (prefs.putBytes("root",operational_root,6)!=6) valid=false;
    } else if (verified_root) {
        valid = false;
        return;
    }
    peers[id] = self;
    if (nonzero(root)) memcpy(peers[255].uid,root,6);
}
void setCatalog(const uint8_t* data,size_t len) {
    uint8_t digest[32] = {};
    const auto* info=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!info || mbedtls_md(info,data,len,digest)!=0) { valid=false; return; }
    memcpy(self.catalog,digest,8);
    peers[id]=self;
}
bool loadReplacementBindings(const uint8_t* deployment) {
    if (!deployment || !nonzero(deployment)) return false;
    if (bindingLoaded) return std::memcmp(bindingDeployment.data(), deployment, bindingDeployment.size()) == 0;
    std::memcpy(bindingDeployment.data(), deployment, bindingDeployment.size());
    nvs_handle_t handle;
    const auto status = nvs_open(kBindingNamespace, NVS_READONLY, &handle);
    if (status == ESP_ERR_NVS_NOT_FOUND) {
        bindingLoaded = true;
        return true;
    }
    if (status != ESP_OK) {
        for (unsigned index = 1; index < 255; ++index) {
            if (bindingOrigin(static_cast<uint8_t>(index))) blockUnverifiedBinding(static_cast<uint8_t>(index));
        }
        return false;
    }
    for (unsigned index = 1; index < 255; ++index) {
        const auto origin = static_cast<uint8_t>(index);
        if (!bindingOrigin(origin)) continue;
        replacement::Binding binding;
        const auto result = readBinding(handle, origin, binding);
        if (result == SlotState::Bound) projectBinding(binding);
        else if (result == SlotState::Unavailable) blockUnverifiedBinding(origin);
    }
    nvs_close(handle);
    bindingLoaded = true;
    return true;
}

bool replacementBindingsAvailable() { return bindingLoaded; }

ReplacementBindingState lookupReplacementBinding(uint8_t origin, replacement::Binding& binding) {
    if (!bindingLoaded || !bindingOrigin(origin) || bindingSlots[origin] == SlotState::Unavailable) {
        return ReplacementBindingState::Unavailable;
    }
    if (bindingSlots[origin] == SlotState::Absent) return ReplacementBindingState::Missing;
    nvs_handle_t handle;
    if (nvs_open(kBindingNamespace, NVS_READONLY, &handle) != ESP_OK) {
        blockUnverifiedBinding(origin);
        return ReplacementBindingState::Unavailable;
    }
    const auto state = readBinding(handle, origin, binding);
    nvs_close(handle);
    if (state != SlotState::Bound || std::memcmp(peers[origin].uid, binding.uid.data(), binding.uid.size())) {
        blockUnverifiedBinding(origin);
        return ReplacementBindingState::Unavailable;
    }
    return ReplacementBindingState::Existing;
}

bool provisionReplacementBinding(const replacement::Binding& binding) {
    if (!bindingLoaded || !validBinding(binding) || bindingSlots[binding.origin] == SlotState::Unavailable) return false;
    nvs_handle_t handle;
    if (nvs_open(kBindingNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
    replacement::Binding current;
    const auto state = readBinding(handle, binding.origin, current);
    const bool saved = state == SlotState::Absent && bindingSlots[binding.origin] == SlotState::Absent
        ? storeBinding(handle, binding) : state == SlotState::Bound && sameBinding(binding, current)
            && bindingSlots[binding.origin] == SlotState::Bound;
    nvs_close(handle);
    if (state == SlotState::Unavailable) blockUnverifiedBinding(binding.origin);
    return saved;
}

bool replaceBinding(const replacement::Binding& expected, const replacement::Binding& next) {
    if (!bindingLoaded || !validBinding(expected) || !validBinding(next) || expected.origin != next.origin
            || bindingSlots[next.origin] != SlotState::Bound || expected.uid == next.uid
            || expected.generation == UINT32_MAX || next.generation != expected.generation + 1
            || !present(next.operationId) || expected.operationId == next.operationId) return false;
    nvs_handle_t handle;
    if (nvs_open(kBindingNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
    replacement::Binding current;
    const auto state = readBinding(handle, expected.origin, current);
    const bool saved = state == SlotState::Bound && sameBinding(current, expected)
        && storeBinding(handle, next, &expected);
    nvs_close(handle);
    if (state != SlotState::Bound) blockUnverifiedBinding(expected.origin);
    return saved;
}

bool observe(uint8_t address,const uint8_t* uid,uint32_t boot) {
    if (!address || !uid || !nonzero(uid) || !boot) return false;
    Stamp& known=peers[address];
    const auto state = bindingSlots[address];
    if (state == SlotState::Unavailable || (state == SlotState::Bound && memcmp(known.uid, uid, 6))) return false;
    if (nonzero(known.uid) && memcmp(known.uid,uid,6)) {
        conflicts[address]=true;
        return false;
    }
    memcpy(known.uid,uid,6);
    known.boot=boot;
    if (address==255 && !nonzero(root)) {
        portENTER_CRITICAL(&identity_mux);
        std::memcpy(root, uid, sizeof(root));
        // Se conserva la asociación aprendida si la configuración aún no declara un despliegue.
        if (!nonzero(deployment_uid)) std::memcpy(deployment_uid, uid, sizeof(deployment_uid));
        portEXIT_CRITICAL(&identity_mux);
        if (prefs.putBytes("root",uid,6)!=6) valid=false;
    }
    return !conflicts[address] && !conflicts[255];
}
bool blocked(uint8_t address) {
    return !valid || conflicts[255] || conflicts[address] || bindingSlots[address] == SlotState::Unavailable;
}
bool peer(uint8_t address,Stamp& stamp) {
    if (!address || blocked(address) || !nonzero(peers[address].uid)) return false;
    stamp=peers[address];
    return true;
}
bool nextNonce(uint8_t* uid,uint32_t& boot,uint32_t& value) {
    if (!valid) return false;
    if (counter==0xFFFFFF && !reserve()) { valid=false; return false; }
    memcpy(uid,self.uid,6); boot=self.boot; value=++counter;
    return true;
}
bool deployment(uint8_t* uid) {
    portENTER_CRITICAL(&identity_mux);
    std::memcpy(uid, deployment_uid, sizeof(deployment_uid));
    portEXIT_CRITICAL(&identity_mux);
    return nonzero(uid);
}
bool gateway(uint8_t* uid) { portENTER_CRITICAL(&identity_mux); memcpy(uid,root,6); portEXIT_CRITICAL(&identity_mux); return nonzero(uid); }
void text(const uint8_t* data,size_t len,char* out) {
    static const char hex[]="0123456789abcdef";
    for(size_t i=0;i<len;++i) { out[2*i]=hex[data[i]>>4]; out[2*i+1]=hex[data[i]&15]; }
    out[2*len]=0;
}
bool parse(const char* value,size_t len,uint8_t* out) {
    if (!value || strlen(value)!=2*len) return false;
    auto digit=[](char c)->int {
        if(c>='0'&&c<='9') return c-'0';
        if(c>='a'&&c<='f') return c-'a'+10;
        if(c>='A'&&c<='F') return c-'A'+10;
        return -1;
    };
    for(size_t i=0;i<len;++i) {
        const int a=digit(value[2*i]),b=digit(value[2*i+1]);
        if(a<0||b<0) return false;
        out[i]=uint8_t(a*16+b);
    }
    return true;
}
}
