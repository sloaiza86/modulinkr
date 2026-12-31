"""Flash y LittleFS simulados para ejecutar los módulos reales de firmware."""

import shlex
import subprocess

FLASH_RUNTIME = r'''
#pragma once
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <map>
#include <string>
#include <vector>
inline uint64_t clock_ms=1000;
inline uint32_t millis() { return clock_ms; }
inline int64_t esp_timer_get_time() { return int64_t(clock_ms) * 1000; }
struct SerialMock { void flush() {} size_t write(const uint8_t*,size_t n){return n;} };
inline SerialMock Serial;
inline std::map<std::string,std::string> files;
inline bool fs_fail=false, write_fail=false, erase_fail=false;
inline bool fs_read_fail=false, fs_short_write=false, fs_rename_fail=false;
struct File {
 std::string path; size_t at=0; bool valid=false;
 explicit operator bool() const {return valid;}
 void close() {}
 size_t size() const{return files[path].size();}
 int read(){auto& s=files[path];return at<s.size()?static_cast<uint8_t>(s[at++]):-1;}
 size_t read(uint8_t* p,size_t n){return readBytes(reinterpret_cast<char*>(p),n);}
 size_t readBytes(char* p,size_t n){auto& s=files[path];n=std::min(n,s.size()-at);std::memcpy(p,s.data()+at,n);at+=n;return n;}
 size_t write(uint8_t c){return write(&c,1);}
 size_t write(const uint8_t* p,size_t n){if(fs_short_write && n)--n;files[path].append(reinterpret_cast<const char*>(p),n);return n;}
 size_t print(const char* p){return write(reinterpret_cast<const uint8_t*>(p),std::strlen(p));}
};
struct FS {
 bool exists(const char* p){return files.count(p)!=0;}
 File open(const char* p,const char* mode){if((fs_fail && *mode=='w') || (fs_read_fail && *mode=='r'))return File{};if(*mode=='w')files[p].clear();return File{p,0,files.count(p)!=0};}
 bool remove(const char* p){return files.erase(p);}
 bool rename(const char* a,const char* b){if(fs_rename_fail || !files.count(a))return false;files[b]=files[a];files.erase(a);return true;}
};
inline FS LittleFS;
using esp_err_t=int;
constexpr int ESP_OK=0;
constexpr int ESP_ERR_NOT_SUPPORTED=0x106, ESP_ERR_NOT_FOUND=0x105;
struct esp_partition_t { const char* label; uint32_t size; };
inline esp_partition_t partition{"ota_1",4096};
inline std::vector<uint8_t> flash(4096,255);
inline std::map<const esp_partition_t*,std::vector<uint8_t>> other_flash;
inline const esp_partition_t* next_partition=&partition;
inline const esp_partition_t* running_partition=&partition;
inline const esp_partition_t* boot_partition=nullptr;
inline std::vector<uint8_t>& partitionFlash(const esp_partition_t* p){return p==&partition?flash:other_flash[p];}
inline int boot_calls=0, confirm_calls=0, rollback_calls=0;
inline bool boot_ok=true;
using esp_ota_img_states_t=int;
constexpr int ESP_OTA_IMG_PENDING_VERIFY=1;
constexpr int ESP_OTA_IMG_VALID=2;
inline int image_state=0;
inline int state_query_status=ESP_OK;
inline bool state_query_failed=false, rollback_failed=false;
inline const esp_partition_t* esp_ota_get_next_update_partition(const void*){return next_partition;}
inline const esp_partition_t* esp_ota_get_running_partition(){return running_partition;}
inline int esp_partition_read(const esp_partition_t* part,size_t off,void* p,size_t n){auto& bytes=partitionFlash(part);if(off+n>bytes.size())return -1;std::memcpy(p,bytes.data()+off,n);return 0;}
inline int esp_partition_write(const esp_partition_t* part,size_t off,const void* p,size_t n){auto& bytes=partitionFlash(part);if(write_fail || off+n>bytes.size())return -1;std::memcpy(bytes.data()+off,p,n);return 0;}
inline int esp_partition_erase_range(const esp_partition_t* part,size_t off,size_t n){auto& bytes=partitionFlash(part);if(erase_fail || off+n>bytes.size())return -1;std::fill(bytes.begin()+off,bytes.begin()+off+n,255);return 0;}
inline int esp_ota_set_boot_partition(const esp_partition_t* p){++boot_calls;if(boot_ok)boot_partition=p;return boot_ok?0:-1;}
inline int esp_ota_get_state_partition(const esp_partition_t*,int* state){if(state_query_failed)return -1;*state=image_state;return state_query_status;}
inline int esp_ota_mark_app_valid_cancel_rollback(){++confirm_calls;image_state=ESP_OTA_IMG_VALID;return 0;}
inline int esp_ota_mark_app_invalid_rollback_and_reboot(){++rollback_calls;return rollback_failed?-1:0;}
'''

RUNTIME = FLASH_RUNTIME + r'''
#include <climits>
#include <openssl/hmac.h>
#include <openssl/sha.h>
struct mbedtls_md_info_t {};
using mbedtls_md_context_t=SHA256_CTX;
constexpr int MBEDTLS_MD_SHA256=1;
inline const mbedtls_md_info_t* mbedtls_md_info_from_type(int){static mbedtls_md_info_t info;return &info;}
inline void mbedtls_md_init(mbedtls_md_context_t*){}
inline int mbedtls_md_setup(mbedtls_md_context_t*,const mbedtls_md_info_t*,int){return 0;}
inline int mbedtls_md_starts(mbedtls_md_context_t* c){return SHA256_Init(c)?0:-1;}
inline int mbedtls_md_update(mbedtls_md_context_t* c,const uint8_t* p,size_t n){return SHA256_Update(c,p,n)?0:-1;}
inline int mbedtls_md_finish(mbedtls_md_context_t* c,uint8_t* p){return SHA256_Final(p,c)?0:-1;}
inline int mbedtls_md_clone(mbedtls_md_context_t* target,const mbedtls_md_context_t* source){*target=*source;return 0;}
inline void mbedtls_md_free(mbedtls_md_context_t*){}
inline int mbedtls_md_hmac(const mbedtls_md_info_t*,const uint8_t* key,size_t kn,const uint8_t* data,size_t n,uint8_t* out){
    if(kn>INT_MAX)return -1;
    return HMAC(EVP_sha256(),key,static_cast<int>(kn),data,n,out,nullptr)?0:-1;
}
'''

ECDSA_RUNTIME = r'''
#pragma once
#include <openssl/ec.h>
#include <openssl/obj_mac.h>
using mbedtls_ecp_group = EC_KEY*;
using mbedtls_ecp_point = EC_POINT*;
using mbedtls_mpi = BIGNUM*;
constexpr int MBEDTLS_ECP_DP_SECP256R1 = NID_X9_62_prime256v1;
inline void mbedtls_ecp_group_init(mbedtls_ecp_group* group){*group=nullptr;}
inline void mbedtls_ecp_point_init(mbedtls_ecp_point* point){*point=nullptr;}
inline void mbedtls_mpi_init(mbedtls_mpi* value){*value=nullptr;}
inline void mbedtls_ecp_group_free(mbedtls_ecp_group* group){EC_KEY_free(*group);}
inline void mbedtls_ecp_point_free(mbedtls_ecp_point* point){EC_POINT_free(*point);}
inline void mbedtls_mpi_free(mbedtls_mpi* value){BN_free(*value);}
inline int mbedtls_ecp_group_load(mbedtls_ecp_group* group,int curve){
    *group=EC_KEY_new_by_curve_name(curve);return *group?0:-1;
}
inline int mbedtls_ecp_point_read_binary(mbedtls_ecp_group* group,mbedtls_ecp_point* point,
                                       const unsigned char* bytes,size_t length){
    const EC_GROUP* curve=EC_KEY_get0_group(*group);
    *point=EC_POINT_new(curve);
    return *point && EC_POINT_oct2point(curve,*point,bytes,length,nullptr)==1?0:-1;
}
inline int mbedtls_mpi_read_binary(mbedtls_mpi* value,const unsigned char* bytes,size_t length){
    *value=BN_bin2bn(bytes,static_cast<int>(length),nullptr);return *value?0:-1;
}
inline int mbedtls_ecdsa_verify(mbedtls_ecp_group* group,const unsigned char* digest,size_t size,
                               const mbedtls_ecp_point* point,const mbedtls_mpi* r,const mbedtls_mpi* s){
    if(EC_KEY_set_public_key(*group,*point)!=1)return -1;
    ECDSA_SIG* signature=ECDSA_SIG_new();
    if(!signature)return -1;
    const int assigned=ECDSA_SIG_set0(signature,BN_dup(*r),BN_dup(*s));
    const bool valid=assigned==1 && ECDSA_do_verify(digest,static_cast<int>(size),signature,*group)==1;
    ECDSA_SIG_free(signature);
    return valid?0:-1;
}
'''


def release_fixture(root, key=None):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils

    key = key or ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_bytes(serialization.Encoding.X962,
                                           serialization.PublicFormat.UncompressedPoint)
    (root / 'firmware_release_key.h').write_text(
        '#pragma once\n#include <cstdint>\nnamespace firmware_release_key {\n'
        'inline constexpr bool configured=true;\n'
        'inline constexpr char source[]="synthetic";\n'
        'inline constexpr uint8_t point[65]={' + ','.join(str(byte) for byte in point) + '};\n}\n')
    (root / 'mbedtls' / 'ecdsa.h').write_text(ECDSA_RUNTIME)

    def sign(data):
        r, s = utils.decode_dss_signature(key.sign(data, ec.ECDSA(hashes.SHA256())))
        return data + bytes(4) + r.to_bytes(32, 'big') + s.to_bytes(32, 'big')

    flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'openssl'], text=True))
    return sign, flags
