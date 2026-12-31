"""Reserva de sesiones y errores de persistencia con NVS simulado."""
from pathlib import Path
import subprocess
import tempfile
import unittest

SRC=Path(__file__).resolve().parents[1]/'src'

ARDUINO=r'''
#pragma once
#include <cstdint>
#include <cstddef>
using portMUX_TYPE=int;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(x) ((void)(x))
#define portEXIT_CRITICAL(x) ((void)(x))
struct Device {uint64_t getEfuseMac(){return 0x060504030201ULL;}};
static Device ESP;
'''
PREFERENCES=r'''
#pragma once
#include <cstdint>
#include <cstddef>
#include <cstring>
extern uint32_t saved_boot;
extern bool fail_write;
extern uint8_t saved_root[6];
struct Preferences {
 bool begin(const char*,bool){return true;}
 uint32_t getUInt(const char*,uint32_t){return saved_boot;}
 size_t putUInt(const char*,uint32_t value){if(fail_write)return 0;saved_boot=value;return 4;}
 size_t getBytesLength(const char* key){return !std::strcmp(key,"root") && saved_root[0] ? sizeof(saved_root) : 0;}
 size_t getBytes(const char* key,void* out,size_t n){if(getBytesLength(key)!=n)return 0;std::memcpy(out,saved_root,n);return n;}
 size_t putBytes(const char* key,const void* bytes,size_t n){if(fail_write || std::strcmp(key,"root") || n!=sizeof(saved_root))return 0;std::memcpy(saved_root,bytes,n);return n;}
};
'''
MD=r'''
#pragma once
#include <cstddef>
#include <cstdint>
enum {MBEDTLS_MD_SHA256=1};
struct mbedtls_md_info_t{};
inline const mbedtls_md_info_t* mbedtls_md_info_from_type(int){static mbedtls_md_info_t info;return &info;}
inline int mbedtls_md(const mbedtls_md_info_t*,const unsigned char*,size_t,unsigned char* out){for(size_t i=0;i<32;++i)out[i]=uint8_t(i+1);return 0;}
'''
NVS=r'''
#pragma once
#include <cstddef>
#include <cstring>
#include <map>
#include <string>
#include <vector>
using nvs_handle_t = unsigned;
enum : unsigned { NVS_READONLY, NVS_READWRITE };
enum : int { ESP_OK, ESP_ERR_NVS_NOT_FOUND, ESP_ERR_NVS_INVALID_LENGTH, ESP_FAIL };
extern bool fail_binding_commit;
inline std::map<std::string, std::vector<uint8_t>>& bindings() {
    static std::map<std::string, std::vector<uint8_t>> values;
    return values;
}
inline std::map<std::string, std::vector<uint8_t>>& pendingBindings() {
    static std::map<std::string, std::vector<uint8_t>> pending;
    return pending;
}
inline int nvs_open(const char*, unsigned mode, nvs_handle_t* result) {
    if (mode == NVS_READONLY && bindings().empty()) return ESP_ERR_NVS_NOT_FOUND;
    *result = mode;
    return ESP_OK;
}
inline void nvs_close(nvs_handle_t mode) {
    if (mode == NVS_READWRITE) pendingBindings().clear();
}
inline int nvs_get_blob(nvs_handle_t, const char* key, void* value, size_t* length) {
    const auto found = bindings().find(key);
    if (found == bindings().end()) return ESP_ERR_NVS_NOT_FOUND;
    if (found->second.size() > *length) return ESP_ERR_NVS_INVALID_LENGTH;
    *length = found->second.size();
    std::memcpy(value, found->second.data(), *length);
    return ESP_OK;
}
inline int nvs_set_blob(nvs_handle_t, const char* key, const void* value, size_t length) {
    const auto* bytes = static_cast<const uint8_t*>(value);
    pendingBindings()[key].assign(bytes, bytes + length);
    return ESP_OK;
}
inline int nvs_commit(nvs_handle_t) {
    if (fail_binding_commit) return ESP_FAIL;
    for (const auto& value : pendingBindings()) bindings()[value.first] = value.second;
    return ESP_OK;
}
'''
HARNESS=r'''
#include "device_identity.h"
#include "register_parent_progress.h"
#include "replacement_ticket.h"
#include <cassert>
#include <cstring>
uint32_t saved_boot=0;bool fail_write=false;
uint8_t saved_root[6]={};
bool fail_binding_commit=false;
int main(){
 assert(deviceid::begin()&&saved_boot==1);
 const uint8_t sender[]={9,9,9,9,9,9},root_uid[]={255,255,255,255,255,255};
 uint8_t uid[6];
 assert(!deviceid::deployment(uid) && !deviceid::gateway(uid));
 deviceid::configure(1,"");
 assert(deviceid::observe(255,root_uid,190));
 assert(deviceid::deployment(uid) && !memcmp(uid,root_uid,6));
 deviceid::configure(1,"ffffffffffff");
 assert(deviceid::deployment(uid) && !memcmp(uid,root_uid,6));
 deviceid::setCatalog(sender,sizeof(sender));RegisterParentProgress enrollment;
 assert(!enrollment.verified(3,sender,255,root_uid,190));
 // Una sola recepción de eco aporta el emisor del salto y el origen raíz en la misma trama.
 assert(deviceid::observe(3,sender,255) && deviceid::observe(255,root_uid,190));
 assert(enrollment.verified(3,sender,255,root_uid,190));
 enrollment.bind(3,10);assert(enrollment.matches(3));
 const uint8_t expected[]={1,2,3,4,5,6};assert(!memcmp(deviceid::own().uid,expected,6));
 replacement::Binding initial, next, read;
 initial.origin = 7;
 initial.uid.fill(0x20);
 initial.generation = 4;
 next = initial;
 next.uid.fill(0x30);
 ++next.generation;
 next.operationId.fill(1);
 using State = deviceid::ReplacementBindingState;
 assert(deviceid::loadReplacementBindings(root_uid));
 assert(deviceid::lookupReplacementBinding(initial.origin,read)==State::Missing);
 assert(deviceid::observe(initial.origin,initial.uid.data(),37));
 fail_binding_commit=true;
 assert(!deviceid::provisionReplacementBinding(initial));
 assert(deviceid::lookupReplacementBinding(initial.origin,read)==State::Missing);
 fail_binding_commit=false;
 assert(deviceid::provisionReplacementBinding(initial));
 assert(deviceid::lookupReplacementBinding(initial.origin,read)==State::Existing && read.uid==initial.uid);
 assert(deviceid::replaceBinding(initial,next));
 assert(!deviceid::replaceBinding(initial,next));
 assert(!deviceid::observe(next.origin,initial.uid.data(),37));
 assert(!deviceid::blocked(next.origin));
 assert(deviceid::observe(next.origin,next.uid.data(),38));
 uint32_t boot=0,counter=0;
 assert(deviceid::nextNonce(uid,boot,counter)&&boot==1&&counter==1);
 assert(deviceid::nextNonce(uid,boot,counter)&&counter==2);
 assert(deviceid::renewSession()&&saved_boot==2);
 assert(deviceid::nextNonce(uid,boot,counter)&&boot==2&&counter==1);
 assert(deviceid::begin()&&saved_boot==3);
 const uint8_t other[]={9,8,7,6,5,4};
 assert(deviceid::observe(2,other,1));
 assert(!deviceid::observe(2,expected,1)&&deviceid::blocked(2));
 assert(!deviceid::observe(255,other,1) && deviceid::blocked(255));
 assert(deviceid::deployment(uid) && !memcmp(uid,root_uid,6));
 assert(deviceid::gateway(uid) && !memcmp(uid,root_uid,6));
 const uint8_t recovered_root[]={5,4,3,7,8,9};
 deviceid::configure(1,"ffffffffffff",recovered_root);
 assert(deviceid::ready() && deviceid::deployment(uid) && !memcmp(uid,root_uid,6));
 assert(deviceid::gateway(uid) && !memcmp(uid,recovered_root,6));
 assert(deviceid::begin() && deviceid::gateway(uid) && !memcmp(uid,recovered_root,6));
 deviceid::configure(1,"ffffffffffff",recovered_root);
 assert(deviceid::deployment(uid) && !memcmp(uid,root_uid,6));
 fail_write=true;
 assert(!deviceid::renewSession()&&!deviceid::ready());
 assert(!deviceid::nextNonce(uid,boot,counter));
 char out[13];deviceid::text(expected,6,out);assert(!strcmp(out,"010203040506"));
 assert(deviceid::parse(out,6,uid)&&!memcmp(uid,expected,6));
 assert(!deviceid::parse("invalid",6,uid));
}
'''


class DeviceIdentityTests(unittest.TestCase):
    def test_real_identity_code_reserves_before_transmitting_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); (root/'mbedtls').mkdir()
            (root/'Arduino.h').write_text(ARDUINO);(root/'Preferences.h').write_text(PREFERENCES)
            (root/'nvs.h').write_text(NVS)
            (root/'mbedtls/md.h').write_text(MD);(root/'test.cpp').write_text(HARNESS)
            subprocess.run(['clang++','-std=c++11','-Wall','-Wextra','-I'+directory,'-I'+str(SRC),str(root/'test.cpp'),str(SRC/'device_identity.cpp'),'-o',str(root/'test')],check=True)
            subprocess.run([str(root/'test')],check=True)


if __name__=='__main__':unittest.main()
