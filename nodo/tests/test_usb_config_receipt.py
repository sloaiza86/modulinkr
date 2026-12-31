"""Ejecuta el guardado USB, los reinicios y los fallos de flash del recibo del Atom."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_route_trace import FS, SRC


HASH = r'''
#pragma once
#include <cstdint>
#include <vector>
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/sha.h>
#endif
#define MBEDTLS_MD_SHA256 1
using mbedtls_md_info_t = int;
struct mbedtls_md_context_t { std::vector<uint8_t> bytes; };
inline const int* mbedtls_md_info_from_type(int) { static int info=1; return &info; }
inline void mbedtls_md_init(mbedtls_md_context_t*) {}
inline int mbedtls_md_setup(mbedtls_md_context_t*,const int*,int) { return 0; }
inline int mbedtls_md_starts(mbedtls_md_context_t* ctx) { ctx->bytes.clear(); return 0; }
inline int mbedtls_md_update(mbedtls_md_context_t* ctx,const uint8_t* data,size_t n) {
    ctx->bytes.insert(ctx->bytes.end(),data,data+n);
    return 0;
}
inline int mbedtls_md(const int*,const uint8_t* data,size_t n,uint8_t* digest) {
#ifdef __APPLE__
    return CC_SHA256(data,static_cast<CC_LONG>(n),digest) ? 0 : -1;
#else
    return SHA256(data,n,digest) ? 0 : -1;
#endif
}
inline int mbedtls_md_finish(mbedtls_md_context_t* ctx,uint8_t* digest) {
    return mbedtls_md(nullptr,ctx->bytes.data(),ctx->bytes.size(),digest);
}
inline void mbedtls_md_free(mbedtls_md_context_t*) {}
'''

NVS = r'''
#pragma once
#include <cassert>
#include <cstdint>
#include <cstring>
#include <vector>

using esp_err_t = int;
using nvs_handle_t = unsigned;
constexpr int NVS_READONLY=0, NVS_READWRITE=1, ESP_ERR_NVS_NOT_FOUND=2, ESP_ERR_NVS_TYPE_MISMATCH=3;
constexpr int nvs_io_error=-1;
inline bool nvs_namespace_exists=false, nvs_held=false;
inline bool nvs_invalid_type=false, nvs_read_fails=false, nvs_commit_fails=false, nvs_commit_ack_lost=false;
inline bool nvs_fail_intent=false, nvs_fail_applied=false, nvs_fail_clear=false;
inline uint8_t nvs_latch=0, nvs_staged=0;
inline unsigned nvs_set_calls=0, nvs_release_commits=0;
inline std::vector<uint8_t> nvs_release_record, nvs_release_staged;
enum class NvsMutation { None, SetHold, SetRelease, EraseHold, EraseRelease };
inline NvsMutation nvs_mutation=NvsMutation::None;

inline esp_err_t nvs_open(const char* name,int mode,nvs_handle_t* handle) {
    assert(!strcmp(name,"ml-cfg-hold"));
    if (nvs_read_fails) return nvs_io_error;
    if (mode==NVS_READONLY && !nvs_namespace_exists) return ESP_ERR_NVS_NOT_FOUND;
    if (mode==NVS_READWRITE) nvs_namespace_exists=true;
    *handle=1;
    return 0;
}
inline void nvs_close(nvs_handle_t) { nvs_mutation=NvsMutation::None; }
inline esp_err_t nvs_get_u8(nvs_handle_t,const char* key,uint8_t* value) {
    assert(!strcmp(key,"held-v1"));
    if (nvs_invalid_type) return ESP_ERR_NVS_TYPE_MISMATCH;
    if (!nvs_held) return ESP_ERR_NVS_NOT_FOUND;
    *value=nvs_latch;
    return 0;
}
inline esp_err_t nvs_get_blob(nvs_handle_t,const char* key,void* value,size_t* len) {
    assert(!strcmp(key,"release-v1"));
    if (nvs_release_record.empty()) return ESP_ERR_NVS_NOT_FOUND;
    if (*len<nvs_release_record.size()) return nvs_io_error;
    *len=nvs_release_record.size();
    memcpy(value,nvs_release_record.data(),*len);
    return 0;
}
inline esp_err_t nvs_set_u8(nvs_handle_t,const char* key,uint8_t value) {
    assert(!strcmp(key,"held-v1") && nvs_release_record.empty());
    ++nvs_set_calls;
    nvs_staged=value;
    nvs_mutation=NvsMutation::SetHold;
    return 0;
}
inline esp_err_t nvs_set_blob(nvs_handle_t,const char* key,const void* bytes,size_t len) {
    assert(!strcmp(key,"release-v1") && nvs_held);
    const auto* data=static_cast<const uint8_t*>(bytes);
    nvs_release_staged.assign(data,data+len);
    nvs_mutation=NvsMutation::SetRelease;
    return 0;
}
inline esp_err_t nvs_erase_key(nvs_handle_t,const char* key) {
    if (!strcmp(key,"held-v1")) {
        assert(nvs_held && nvs_release_record.size()>8 && nvs_release_record[7]=='2');
        nvs_mutation=NvsMutation::EraseHold;
    } else {
        assert(!strcmp(key,"release-v1") && !nvs_held && !nvs_release_record.empty());
        nvs_mutation=NvsMutation::EraseRelease;
    }
    return 0;
}
inline esp_err_t nvs_commit(nvs_handle_t) {
    assert(nvs_mutation!=NvsMutation::None);
    if (nvs_commit_fails) return nvs_io_error;
    switch (nvs_mutation) {
    case NvsMutation::SetHold:
        nvs_latch=nvs_staged; nvs_held=true; break;
    case NvsMutation::SetRelease:
        if ((nvs_release_staged[7]=='1' && nvs_fail_intent) ||
            (nvs_release_staged[7]=='2' && nvs_fail_applied)) return nvs_io_error;
        nvs_release_record=nvs_release_staged; ++nvs_release_commits; break;
    case NvsMutation::EraseHold:
        if (nvs_fail_clear) return nvs_io_error;
        nvs_held=false; break;
    case NvsMutation::EraseRelease:
        nvs_release_record.clear(); break;
    default: assert(false);
    }
    nvs_mutation=NvsMutation::None;
    return nvs_commit_ack_lost ? nvs_io_error : 0;
}
'''


HARNESS = r'''
#include <Arduino.h>
#include <ArduinoJson.h>
#include <LittleFS.h>
#include <esp_partition.h>
#include <mbedtls/md.h>
#include <nvs.h>
#include <cassert>
#include <new>
#include "cfgota.h"
#include "configstore.h"

// USB_LIMIT
using configstore::UsbState;
std::vector<std::string> replies;
bool restarted = false;
std::string payload = "new";
const std::string id = "a123456789abcdefa123456789abcdef";
std::string digest;
void respond(const char* s) { replies.emplace_back(s); }
void respondErr(const char* s) { respond((std::string("CFG:ERR ")+s).c_str()); }
bool readPayload(uint8_t* p, size_t n) {
    if (n != payload.size()) return false;
    memcpy(p,payload.data(),n); return true;
}
namespace cfg {
struct Config { uint8_t node_id = 41; const char* deployment_id = "020304050607"; };
bool load(const char*,Config&,char*,size_t) { return true; }
}
struct { bool configured{}; const cfg::Config* config{}; } g_id;
namespace rak { bool busy(){return false;} bool approved(){return true;} }
namespace deviceid {
struct Stamp { uint8_t uid[6] = {1,2,3,4,5,6}; };
Stamp own() { return {}; }
void text(const uint8_t* uid,size_t n,char* out) {
    for (size_t i=0;i<n;++i) snprintf(out+2*i,3,"%02x",uid[i]);
}
}
const char* g_prepare_samples(uint8_t){return nullptr;}
struct { void flush(){} } Serial;
struct { void restart(){ restarted=true; } } ESP;
void delay(unsigned) {}
void sendConfigurationData(char* bytes,size_t length,const char* prefix) {
    replies.emplace_back(std::string(prefix)+std::string(bytes,length));
    free(bytes);
}
// USB_HANDLERS

void send(const std::string& hash, const std::string& operation=id) {
    replies.clear(); restarted=false;
    handlePut((std::to_string(payload.size())+" "+hash+" "+operation).c_str());
}
void expect(const std::string& line) { assert(!replies.empty() && replies.back()==line); }
void expectStatus(const std::string& state,const std::string& reason="") {
    handleConfigStatus();
    const bool empty=state=="none";
    expect("CFG:CONFIG.STATUS {\"device_uid\":\"010203040506\",\"operation_id\":\""+(empty?"":id)
        +"\",\"config_hash\":\""+(empty?"":digest)+"\",\"origin\":"+(empty?"0":"41")
        +",\"state\":\""+state+"\",\"reason\":\""+reason+"\",\"backup_pending\":"
        +(configstore::usbBackupPending()?"true":"false")+",\"backup_recovery_required\":"
        +(configstore::usbBackupNeedsRecovery()?"true":"false")+"}");
}
std::string active() {
    size_t len=0;
    char* bytes=configstore::read(len);
    assert(bytes); std::string result(bytes,len); free(bytes);
    return result;
}
void oldConfig() {
    bool guarded=true;
    assert(!configstore::saveCandidate("old",3,nullptr,guarded) && !guarded);
}
void save() {
    send(digest);
    assert(restarted && replies.size()==2 && replies[0]=="CFG:READY "+id);
    expect("CFG:OK "+id+" saved");
    assert(active()=="new");
    expectStatus("saved");
}
void failRename(const std::string& to, unsigned skip=0, unsigned failures=1) {
    fail_target=to; skip_renames=skip; fail_count=failures;
}

const std::string replacement_json = "{\r\n  \"node\": { \"id\": 41 }\r\n}\n";
const char* held_record = "/config.replacement";
const char* held_temporary = "/config.replacement.tmp";
using configstore::ReplacementState;

configstore::ReplacementReceipt replacementReceipt(const std::string& value) {
    configstore::ReplacementReceipt receipt;
    uint8_t bytes[32];
    assert(sha256(reinterpret_cast<const uint8_t*>(value.data()), value.size(), bytes));
    memcpy(receipt.operation_id, id.c_str(), sizeof(receipt.operation_id));
    for (size_t i = 0; i < sizeof(bytes); ++i) snprintf(receipt.config_hash + 2*i, 3, "%02x", bytes[i]);
    receipt.origin = 41;
    return receipt;
}

const char* saveReplacement(const std::string& value, const configstore::ReplacementReceipt& receipt) {
    return configstore::saveHeldReplacement(value.data(), value.size(), receipt);
}

void expectReplacement(const configstore::ReplacementReceipt& expected) {
    size_t len;
    configstore::ReplacementReceipt receipt;
    assert(configstore::replacementState()==ReplacementState::Held);
    char* bytes=configstore::readHeldReplacement(len, receipt);
    assert(bytes && len==replacement_json.size() && bytes[len]=='\0');
    assert(std::string(bytes,len)==replacement_json);
    assert(receipt.origin==expected.origin && !strcmp(receipt.operation_id,expected.operation_id) &&
           !strcmp(receipt.config_hash,expected.config_hash));
    free(bytes);
}

void expectBlockedReplacement() {
    size_t len=9;
    auto receipt=replacementReceipt(replacement_json);
    assert(configstore::replacementState()==ReplacementState::Blocked);
    assert(!configstore::readHeldReplacement(len, receipt) && len==0 && receipt.origin==0);
    assert(!configstore::read(len) && len==0);
}

void testReplacement(const std::string& scenario) {
    auto receipt=replacementReceipt(replacement_json);
    assert(configstore::replacementState()==ReplacementState::None);
    if (scenario=="hold_first") {
        assert(!configstore::exists() && !saveReplacement(replacement_json,receipt));
        assert(nvs_held && nvs_set_calls==1);
        expectReplacement(receipt);
        assert(configstore::begin() && !configstore::exists());
        expectReplacement(receipt);
        return;
    }
    oldConfig();
    assert(configstore::writePending("pending",7,1800000000U));
    const auto normal=disk;
    if (scenario=="hold_latch_before_littlefs") {
        fail_held_open=true;
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_save_interrupted"));
        assert(nvs_held && nvs_set_calls==1 && !disk.count(held_temporary) && !disk.count(held_record));
        fail_held_open=false;
        assert(configstore::begin());
        expectBlockedReplacement();
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_record_unavailable"));
    } else if (scenario=="hold_entries_lost") {
        assert(!saveReplacement(replacement_json,receipt));
        expectReplacement(receipt);
        disk.erase(held_record);
        disk.erase(held_temporary);
        assert(configstore::begin() && nvs_held && configstore::exists());
        expectBlockedReplacement();
        assert(!configstore::remove() && !configstore::writePending("wrong",5,1800000000U));
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_record_unavailable"));
    } else if (scenario=="hold_nvs_commit_uncertain") {
        nvs_commit_fails=true;
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_guard_unavailable"));
        assert(!nvs_held && !disk.count(held_temporary) && !disk.count(held_record));
        expectBlockedReplacement();
        nvs_commit_fails=false;
        assert(configstore::begin() && configstore::replacementState()==ReplacementState::None);
        nvs_commit_ack_lost=true;
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_guard_unavailable"));
        assert(nvs_held && !disk.count(held_temporary) && !disk.count(held_record));
        assert(configstore::begin());
        expectBlockedReplacement();
    } else if (scenario=="hold_nvs_unavailable") {
        nvs_read_fails=true;
        assert(configstore::begin());
        expectBlockedReplacement();
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_guard_unavailable"));
        assert(!nvs_set_calls && !disk.count(held_temporary) && !disk.count(held_record));
        mount_fails=true;
        assert(!configstore::begin() && format_calls==0);
        expectBlockedReplacement();
    } else if (scenario=="hold_nvs_corrupted") {
        assert(!saveReplacement(replacement_json,receipt));
        expectReplacement(receipt);
        nvs_invalid_type=true;
        assert(configstore::begin());
        expectBlockedReplacement();
        nvs_invalid_type=false;
        nvs_latch=0;
        assert(configstore::begin());
        expectBlockedReplacement();
        nvs_held=false;
        assert(configstore::begin() && disk.count(held_record));
        expectBlockedReplacement();
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_guard_unavailable"));
    } else if (scenario=="hold_rename_cut") {
        failRename(held_record);
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_save_interrupted"));
        assert(disk.count(held_temporary) && !disk.count(held_record) && configstore::begin());
        expectBlockedReplacement();
        auto other=receipt;
        other.operation_id[0]='b';
        assert(!strcmp(saveReplacement(replacement_json,other),"replacement_record_conflict"));
        assert(!saveReplacement(replacement_json,receipt) && !disk.count(held_temporary));
        expectReplacement(receipt);
    } else if (scenario=="hold_partial") {
        short_write=true;
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_save_interrupted"));
        short_write=false;
        assert(configstore::begin());
        expectBlockedReplacement();
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_record_unavailable"));
    } else if (scenario=="hold_mismatch") {
        assert(!strcmp(saveReplacement("changed",receipt),"hash_mismatch"));
        receipt.origin=255;
        assert(!strcmp(saveReplacement(replacement_json,receipt),"invalid_replacement_record"));
        assert(!nvs_set_calls && !nvs_held && !disk.count(held_temporary) && !disk.count(held_record));
        assert(configstore::replacementState()==ReplacementState::None && active()=="old");
        return;
    } else {
        assert(!saveReplacement(replacement_json,receipt) && configstore::begin());
        expectReplacement(receipt);
        if (scenario=="hold_corrupted") {
            const auto saved=disk.at(held_record);
            for (size_t index : {size_t(0),size_t(8),size_t(104),saved.size()-1}) {
                disk[held_record]=saved;
                disk[held_record][index]^=1;
                assert(configstore::begin());
                expectBlockedReplacement();
                assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_record_unavailable"));
            }
            disk[held_record].clear();
            assert(configstore::begin());
            expectBlockedReplacement();
        } else {
            auto other=receipt;
            ++other.origin;
            assert(!strcmp(saveReplacement(replacement_json,other),"replacement_record_conflict"));
            assert(!strcmp(saveReplacement("other",replacementReceipt("other")),"replacement_record_conflict"));
            assert(!saveReplacement(replacement_json,receipt));
            const auto held=disk;
            bool guarded=true;
            size_t len=3;
            assert(!configstore::read(len) && len==0);
            assert(!configstore::readPending(len) && len==0 && !configstore::pendingAt());
            assert(!strcmp(configstore::saveCandidate("wrong",5,nullptr,guarded),"replacement_configuration_held"));
            assert(!configstore::remove() && !configstore::writePending("wrong",5,1800000000U));
            assert(!configstore::confirmTrial() && !configstore::revertTrial("network_timeout"));
            configstore::clearPending();
            configstore::failUsbTrial("invalid_configuration");
            assert(disk==held);
        }
    }
    for (const auto& entry : normal) assert(disk.at(entry.first)==entry.second);
}

void expectReleased(const configstore::ReplacementReceipt& expected) {
    assert(configstore::replacementState()==ReplacementState::None && !nvs_held);
    assert(active()==replacement_json && !configstore::pendingAt());
    configstore::ReplacementReceipt actual;
    assert(configstore::releasedReplacementReceipt(actual) && actual.origin==expected.origin &&
           !strcmp(actual.operation_id,expected.operation_id) && !strcmp(actual.config_hash,expected.config_hash));
    const auto& usb=configstore::usbReceipt();
    assert(usb.state==UsbState::Saved && !configstore::trialPending() &&
           !strcmp(usb.operation_id,expected.operation_id) && !strcmp(usb.config_hash,expected.config_hash));
    assert(!disk.count(held_record) && !disk.count(held_temporary));
}

void testRelease(const std::string& scenario) {
    const auto receipt=replacementReceipt(replacement_json);
    oldConfig();
    assert(configstore::writePending("pending",7,1800000000U));
    const auto previous=disk.at("/config.json");
    assert(!saveReplacement(replacement_json,receipt));
    if (scenario=="release_no_intent") {
        assert(configstore::begin());
        expectReplacement(receipt);
        disk["/config.release.tmp"]=std::vector<uint8_t>(replacement_json.begin(),replacement_json.end());
        assert(configstore::begin());
        auto other=receipt;
        other.operation_id[0]='f';
        assert(!strcmp(configstore::releaseVerifiedReplacement(other),"replacement_record_conflict"));
        other=receipt;
        other.origin=42;
        assert(!strcmp(configstore::releaseVerifiedReplacement(other),"replacement_record_conflict"));
        other=receipt;
        other.config_hash[0]=other.config_hash[0]=='b' ? 'a' : 'b';
        assert(!strcmp(configstore::releaseVerifiedReplacement(other),"replacement_record_conflict"));
        expectReplacement(receipt);
        assert(nvs_release_record.empty() && disk.at("/config.json")==previous);
        return;
    }
    if (scenario=="release_intent_write_failed") {
        nvs_fail_intent=true;
        assert(!strcmp(configstore::releaseVerifiedReplacement(receipt),"replacement_release_interrupted"));
        assert(disk.at("/config.json")==previous && nvs_release_record.empty() && !disk.count("/config.release.tmp"));
        nvs_fail_intent=false;
        assert(configstore::begin());
        expectReplacement(receipt);
        return;
    }
    if (scenario=="release_rename_cut") failRename("/config.json");
    if (scenario=="release_after_rename") failRename("/config.trial");
    if (scenario=="release_applied_commit_cut" || scenario=="release_lost_data") nvs_fail_applied=true;
    if (scenario=="release_latch_cut") nvs_fail_clear=true;
    if (scenario=="release_timer_unreadable") fail_pending_read=true;
    if (scenario=="release_rename_cut" || scenario=="release_after_rename" ||
            scenario=="release_applied_commit_cut" || scenario=="release_latch_cut" || scenario=="release_lost_data" ||
            scenario=="release_timer_unreadable") {
        assert(!strcmp(configstore::releaseVerifiedReplacement(receipt),"replacement_release_interrupted"));
        expectBlockedReplacement();
        assert(nvs_held && !nvs_release_record.empty());
        if (scenario=="release_rename_cut") assert(disk.at("/config.json")==previous);
        else assert(std::string(disk.at("/config.json").begin(),disk.at("/config.json").end())==replacement_json);
        if (scenario=="release_lost_data") {
            assert(!disk.count(held_record));
            disk["/config.json"]=previous;
            disk["/config.release.tmp"]=std::vector<uint8_t>(replacement_json.begin(),replacement_json.end());
            nvs_fail_applied=false;
            assert(configstore::begin());
            expectBlockedReplacement();
            assert(disk.at("/config.json")==previous);
            return;
        }
        nvs_fail_applied=nvs_fail_clear=fail_pending_read=false;
        assert(configstore::begin());
    } else {
        assert(!configstore::releaseVerifiedReplacement(receipt));
        assert(configstore::begin());
    }
    expectReleased(receipt);
    const auto installed=disk;
    const unsigned commits=nvs_release_commits;
    assert(!configstore::releaseVerifiedReplacement(receipt) && disk==installed && nvs_release_commits==commits);
    if (scenario=="release_exact") {
        assert(!strcmp(saveReplacement(replacement_json,receipt),"replacement_already_released"));
        auto other=receipt;
        other.operation_id[0]='f';
        assert(!strcmp(configstore::releaseVerifiedReplacement(other),"replacement_release_conflict"));
        bool guarded=false;
        assert(configstore::confirmTrial() && !configstore::usbBackupPending());
        assert(!configstore::saveCandidate("later",5,nullptr,guarded));
        assert(!strcmp(configstore::releaseVerifiedReplacement(receipt),"replacement_release_conflict"));
        assert(active()=="later");
    }
    if (scenario=="release_next_hold_cut") {
        auto other=receipt;
        other.operation_id[0]='f';
        fail_held_open=true;
        assert(!strcmp(saveReplacement(replacement_json,other),"replacement_save_interrupted"));
        assert(nvs_held && nvs_release_record.empty() && !disk.count(held_record));
        assert(configstore::begin());
        expectBlockedReplacement();
        assert(!strcmp(configstore::releaseVerifiedReplacement(receipt),"replacement_record_unavailable"));
    }
}

const uint8_t testDeployment[]={2,3,4,5,6,7};
using configstore::RemoteBackupState;

std::vector<uint8_t> remoteOperation(uint8_t value) {
    return std::vector<uint8_t>(16,value);
}

std::string remoteBytes(unsigned value) { return "{\"node\": {\"id\": 41}, \"revision\": " + std::to_string(value) + "}\n"; }

const char* saveRemote(uint8_t operation,uint32_t at=0) {
    const auto id=remoteOperation(operation);
    const auto bytes=remoteBytes(operation);
    bool guarded=true;
    return configstore::saveRemoteCandidate(bytes.data(),bytes.size(),id.data(),testDeployment,41,operation!=1,at,guarded);
}

configstore::RemoteBackupReceipt remoteReceipt(int operation) {
    const auto id=remoteOperation(uint8_t(operation));
    return configstore::remoteBackup(operation ? id.data() : nullptr,testDeployment,41);
}

void expectRemote(uint8_t operation,RemoteBackupState state,uint32_t boot=0) {
    const auto id=remoteOperation(operation);
    const auto receipt=remoteReceipt(operation);
    assert(receipt.state==state && receipt.boot_id==boot);
    if (state!=RemoteBackupState::Unknown) {
        assert(!memcmp(receipt.operation,id.data(),id.size()) && receipt.origin==41);
        assert(!memcmp(receipt.deployment,testDeployment,sizeof(testDeployment)));
        assert(receipt.radio==(operation!=1));
    }
    size_t size=0;
    char* bytes=configstore::readRemoteBackup(id.data(),size);
    if (state==RemoteBackupState::Confirmed) {
        assert(bytes && std::string(bytes,size)==remoteBytes(operation));
        uint8_t expected[32];
        assert(sha256(reinterpret_cast<const uint8_t*>(bytes),size,expected));
        assert(!memcmp(expected,receipt.digest,sizeof(expected)));
        free(bytes);
    } else assert(!bytes && !size);
}

std::string sizedDocument(size_t bytes) {
    const std::string prefix = R"({"node":{"id":41,"deployment_id":"020304050607","name":"Estación"},"padding":")";
    return prefix + std::string(bytes - prefix.size() - 2, 'x') + "\"}";
}

void testUsbLimit() {
    payload = sizedDocument(16385);
    send(digest);
    expect("CFG:ERR "+id+" length_out_of_range");
    assert(!restarted && !configstore::exists());
    payload = sizedDocument(16384);
    digest = replacementReceipt(payload).config_hash;
    oldConfig();
    send(digest);
    expect("CFG:OK "+id+" saved");
    assert(restarted && configstore::begin() && active() == payload);
    assert(configstore::confirmTrial() && configstore::begin());
    expectStatus("confirmed");
    const std::string request = id + " " + digest;
    handleConfigBackup(request.c_str(), false);
    expect("CFG:CONFIG.BACKUP.DATA "+payload);
    handleConfigBackup(request.c_str(), true);
    expect("CFG:CONFIG.BACKUP.ACK.OK");
    bool guarded = false;
    assert(!configstore::saveCandidate("edited", 6, nullptr, guarded) && guarded);
    assert(configstore::begin() && configstore::revertTrial("network_timeout"));
    assert(configstore::begin() && active() == payload);
}

void testMeshLimit() {
    const auto doc = sizedDocument(4096);
    const auto* data = reinterpret_cast<const uint8_t*>(doc.data());
    uint8_t expected[32];
    assert(sha256(data, doc.size(), expected));
    for (int i = 31; i >= 0; --i)
        assert(cfgota::onPush(1, i, 32, i*128, data+i*128, 128));
    assert(!cfgota::onPush(1, 31, 32, 4096, data, 1));
    const char* text = nullptr;
    size_t size = 0;
    assert(cfgota::verify(1, 4097, expected, text, size) == cfgota::Result::TOO_BIG);
    assert(cfgota::verify(1, 4096, expected, text, size) == cfgota::Result::APPLIED);
    assert(size == 4096 && text[size] == '\0' && doc == text);
    const auto op = remoteOperation(2);
    oldConfig();
    bool guarded = false;
    assert(!configstore::saveRemoteCandidate(text, size, op.data(), testDeployment, 41, true, 0, guarded));
    cfgota::reset();
    assert(guarded && configstore::begin() && active() == doc && configstore::confirmTrial(245));
    assert(configstore::begin());
    const auto receipt = remoteReceipt(2);
    assert(receipt.state == RemoteBackupState::Confirmed && receipt.origin == 41 && receipt.boot_id == 245);
    assert(!memcmp(expected, receipt.digest, sizeof(expected)));
    char* backup = configstore::readRemoteBackup(op.data(), size);
    assert(backup && std::string(backup, size) == doc);
    free(backup);
}

void testRemoteQueue() {
    oldConfig();
    for (uint8_t id=1; id<=4; ++id) {
        assert(!saveRemote(id) && configstore::begin() && configstore::trialPending());
        assert(!strcmp(saveRemote(id+10),"remote_backup_operation_pending"));
        expectRemote(id,RemoteBackupState::Pending);
        assert(configstore::confirmTrial(240+id));
        expectRemote(id,id==1 ? RemoteBackupState::Confirmed : RemoteBackupState::Pending,240+id);
    }
    assert(configstore::usbReceipt().state==UsbState::None);
    assert(remoteReceipt(0).operation[0]==1);
    assert(!strcmp(saveRemote(5),"remote_backup_queue_full"));
    bool usb_guarded=false;
    const auto usb_candidate=remoteBytes(6);
    assert(!strcmp(configstore::saveCandidate(usb_candidate.data(),usb_candidate.size(),nullptr,usb_guarded),
                   "remote_backup_delivery_pending"));
    const auto third=remoteOperation(3);
    assert(!configstore::acknowledgeRemoteBackup(third.data(),41));
    assert(active()==remoteBytes(4));
    const auto first=remoteOperation(1);
    assert(!configstore::acknowledgeRemoteBackup(first.data(),42));
    failRename("/config.trial");
    assert(!configstore::acknowledgeRemoteBackup(first.data(),41));
    expectRemote(1,RemoteBackupState::Confirmed,241);
    assert(configstore::acknowledgeRemoteBackup(first.data(),41));
    assert(configstore::begin() && configstore::acknowledgeRemoteBackup(first.data(),41));
    expectRemote(1,RemoteBackupState::Delivered,241);
    assert(remoteReceipt(0).operation[0]==2);
    assert(!saveRemote(5,1800000000U));
    assert(configstore::begin() && configstore::remotePending() && configstore::pendingAt()==1800000000U);
    assert(active()==remoteBytes(4));
    expectRemote(5,RemoteBackupState::Pending);
    bool guarded=false;
    assert(!configstore::applyRemotePending(guarded) && guarded);
    configstore::clearPending();
    assert(configstore::begin() && configstore::confirmTrial(245));
    expectRemote(5,RemoteBackupState::Pending,245);
    expectRemote(1,RemoteBackupState::Delivered,241);
    assert(configstore::acknowledgeRemoteBackup(first.data(),41));
    const uint8_t anotherDeployment[]={1,1,1,1,1,1};
    assert(configstore::remoteBackup(first.data(),anotherDeployment,41).state==RemoteBackupState::Unknown);
    assert(remoteReceipt(0).operation[0]==2);
    for (uint8_t id=2; id<=4; ++id) {
        const auto operation=remoteOperation(id);
        expectRemote(id,RemoteBackupState::Confirmed,240+id);
        assert(configstore::acknowledgeRemoteBackup(operation.data(),41));
    }
    expectRemote(5,RemoteBackupState::Confirmed,245);
}

void testRemoteRecovery() {
    oldConfig();
    failRename("/config.trial",2);
    assert(!saveRemote(1));
    assert(configstore::begin() && configstore::trialPending());
    expectRemote(1,RemoteBackupState::Pending);
    assert(active()==remoteBytes(1));
    assert(configstore::confirmTrial(350));
    expectRemote(1,RemoteBackupState::Confirmed,350);

    failRename("/config.trial",1);
    assert(!saveRemote(2,1800000000U));
    assert(configstore::begin() && configstore::remotePending());
    bool guarded=false;
    assert(!configstore::applyRemotePending(guarded));
    configstore::clearPending();
    assert(configstore::begin() && configstore::trialPending());
    failRename("/config.trial",1);
    assert(configstore::revertTrial("network_timeout"));
    assert(configstore::begin() && !configstore::trialPending());
    expectRemote(2,RemoteBackupState::Reverted);
    expectRemote(1,RemoteBackupState::Confirmed,350);
    assert(active()==remoteBytes(1));

    failRename("/config.json");
    assert(!strcmp(saveRemote(3),"flash_write_failed"));
    assert(configstore::begin());
    expectRemote(3,RemoteBackupState::Failed);
    expectRemote(1,RemoteBackupState::Confirmed,350);
    assert(active()==remoteBytes(1));
}

struct UsbLegacyRecord { uint8_t pending; configstore::UsbReceipt receipt; };
struct UsbLegacyRemoteSlot { configstore::RemoteBackupReceipt receipt; uint8_t phase; uint32_t sequence; };
struct UsbLegacyRemoteRecord : UsbLegacyRecord {
    UsbLegacyRemoteSlot remote[4];
    configstore::RemoteBackupReceipt delivered[16];
};

std::string configurationHash(const std::string& value) {
    uint8_t bytes[32];
    assert(sha256(reinterpret_cast<const uint8_t*>(value.data()),value.size(),bytes));
    char hex[65];
    for(size_t i=0;i<sizeof(bytes);++i) snprintf(hex+2*i,3,"%02x",bytes[i]);
    return hex;
}

void testGatewayRecoveryConfigAtomic() {
    payload = R"({"node":{"id":41,"unknown_field":{"value":true}},"transport":{"lora":{"security":{"enabled":true,"key":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},"other":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},"mqtt":{"password":"test-value"}}})";
    digest = configurationHash(payload);
    send(digest);
    assert(restarted && active() == payload);
    std::array<uint8_t,16> expected, candidate;
    expected.fill(0xAA);
    candidate.fill(0x34);
    assert(!configstore::gatewayRecoveryWritable());
    assert(configstore::confirmTrial(12) && configstore::usbBackupPending());
    assert(!strcmp(configstore::applyGatewayRecoveryKey(expected,candidate), "gateway_recovery_configuration_busy"));
    assert(configstore::acknowledgeUsbBackup(id.c_str(),digest.c_str()));
    assert(configstore::gatewayRecoveryWritable());
    const auto receipt = disk.at("/config.trial");
    const auto before = disk.at("/config.json");
    failRename("/config.json");
    assert(!strcmp(configstore::applyGatewayRecoveryKey(expected,candidate), "gateway_recovery_configuration_write_failed"));
    assert(disk.at("/config.json")==before && disk.at("/config.trial")==receipt);
    assert(!disk.count("/config.recovery.tmp"));
    short_write=true;
    assert(!strcmp(configstore::applyGatewayRecoveryKey(expected,candidate), "gateway_recovery_configuration_write_failed"));
    assert(disk.at("/config.json")==before && disk.at("/config.trial")==receipt);
    short_write=false;
    assert(!configstore::applyGatewayRecoveryKey(expected,candidate));
    assert(configstore::begin() && !configstore::trialPending() && !configstore::usbBackupPending());
    assert(disk.at("/config.trial")==receipt && !disk.count("/config.recovery.tmp"));
    auto reconciled=payload;
    const auto key_offset=reconciled.find("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA");
    reconciled.replace(key_offset,32,"34343434343434343434343434343434");
    assert(active()==reconciled);
    assert(!strcmp(configstore::applyGatewayRecoveryKey(expected,candidate), "gateway_recovery_configuration_mismatch"));
    assert(active()==reconciled);
}

void testUsbBackupAck() {
    oldConfig();
    save();
    assert(configstore::begin() && configstore::confirmTrial());
    assert(configstore::usbBackupPending() && !configstore::usbBackupNeedsRecovery());
    assert(configstore::begin() && configstore::usbBackupPending());
    bool guarded=true;
    failRename("/config.usb.json");
    assert(!strcmp(saveRemote(8),"usb_config_backup_pending"));
    assert(configstore::usbBackupPending());
    assert(!strcmp(configstore::saveCandidate("edited",6,nullptr,guarded),"usb_config_backup_pending"));
    assert(!configstore::writePending("edited",6,1800000000U) && !configstore::remove());
    const auto replacement=replacementReceipt(replacement_json);
    assert(!strcmp(saveReplacement(replacement_json,replacement),"usb_config_backup_pending"));
    send(digest,"d23456789abcdef0d23456789abcdef0");
    expect("CFG:ERR d23456789abcdef0d23456789abcdef0 usb_config_backup_pending");
    handleConfigBackup((id+digest).c_str(),true);
    expect("CFG:ERR usb_config_backup_request_invalid");
    handleConfigBackup((id+" "+std::string(64,'c')).c_str(),true);
    expect("CFG:ERR usb_config_backup_ack_rejected");
    const auto command=id+" "+digest;
    assert(!saveRemote(8) && configstore::begin() && configstore::confirmTrial(262));
    assert(!saveRemote(9) && configstore::begin() && configstore::confirmTrial(263));
    const auto newest = active();
    assert(configstore::usbBackupPending());
    handleConfigBackup(command.c_str(),false);
    expect("CFG:CONFIG.BACKUP.DATA new");
    failRename("/config.trial");
    handleConfigBackup(command.c_str(),true);
    expect("CFG:ERR usb_config_backup_ack_rejected");
    assert(configstore::begin() && configstore::usbBackupPending());
    handleConfigBackup(command.c_str(),true);
    expect("CFG:CONFIG.BACKUP.ACK.OK");
    assert(configstore::begin() && !configstore::usbBackupPending());
    handleConfigBackup(command.c_str(),true);
    expect("CFG:CONFIG.BACKUP.ACK.OK");
    assert(active()==newest && !LittleFS.exists("/config.usb.json"));
}

void testUsbBackupLegacy(bool with_remote) {
    oldConfig();
    if (with_remote) {
        assert(!saveRemote(9) && configstore::begin() && configstore::confirmTrial(267));
        const auto operation=remoteOperation(9);
        assert(configstore::acknowledgeRemoteBackup(operation.data(),41));
    }
    save();
    assert(configstore::begin() && configstore::confirmTrial());
    disk["/config.trial"].resize(with_remote ? sizeof(UsbLegacyRemoteRecord) : sizeof(UsbLegacyRecord));
    assert(configstore::begin() && configstore::usbBackupPending() && !configstore::usbBackupNeedsRecovery());
    if (with_remote) expectRemote(9,RemoteBackupState::Delivered,267);
    assert(configstore::acknowledgeUsbBackup(id.c_str(),digest.c_str()));
    assert(configstore::begin() && !configstore::usbBackupPending());
}

void testUsbBackupRepair() {
    oldConfig();
    save();
    assert(configstore::begin() && configstore::confirmTrial());
    disk["/config.prev.json"]=disk["/config.json"];
    disk["/config.json"]={'l','i','v','e'};
    const auto command=id+" "+digest;
    assert(configstore::begin() && configstore::usbBackupPending() && !configstore::usbBackupNeedsRecovery());
    handleConfigBackup(command.c_str(),false);
    expect("CFG:CONFIG.BACKUP.DATA new");
    assert(active()=="live");

    disk.erase("/config.prev.json");
    assert(configstore::begin() && configstore::usbBackupNeedsRecovery());
    handleConfigBackup(command.c_str(),true);
    expect("CFG:ERR usb_config_backup_ack_rejected");
    assert(!strcmp(saveRemote(7),"usb_config_backup_pending"));
    payload="repair";
    const auto new_hash=configurationHash(payload);
    const std::string new_id="d23456789abcdef0d23456789abcdef0";
    failRename("/config.json");
    send(new_hash,new_id);
    assert(configstore::begin() && configstore::usbBackupNeedsRecovery());
    assert(configstore::usbReceipt().operation_id==id && active()=="live");

    failRename("/config.trial",1);
    send(new_hash,new_id);
    expect("CFG:ERR "+new_id+" save_interrupted");
    disk["/config.json"]={'l','i','v','e'};
    assert(configstore::begin() && configstore::usbBackupNeedsRecovery());
    assert(configstore::usbReceipt().operation_id==id);

    failRename("/config.trial",1);
    send(new_hash,new_id);
    expect("CFG:ERR "+new_id+" save_interrupted");
    assert(configstore::begin() && configstore::awaitingUsbConfirmation());
    assert(configstore::usbReceipt().operation_id==new_id && active()==payload);
    assert(configstore::confirmTrial() && configstore::usbBackupPending() && !configstore::usbBackupNeedsRecovery());
    assert(!configstore::acknowledgeUsbBackup(id.c_str(),digest.c_str()));
    assert(configstore::acknowledgeUsbBackup(new_id.c_str(),new_hash.c_str()));
}

int main(int argc,char** argv) {
    assert(argc==3);
    const std::string scenario=argv[1];
    digest=argv[2];
    assert(configstore::replacementState()==ReplacementState::Blocked);
    if (scenario=="blank_storage" || scenario=="unreadable_storage" || scenario=="used_storage") {
        mount_fails = true;
        if (scenario=="used_storage") flash_last_byte = 0xAA;
        if (scenario=="unreadable_storage") flash_read_fails = true;
        const bool blank = scenario=="blank_storage";
        assert(configstore::begin()==blank && format_calls==(blank ? 1u : 0u));
        return 0;
    }
    assert(configstore::begin());
    if (scenario=="usb_limit") { testUsbLimit(); return 0; }
    if (scenario=="mesh_limit") { testMeshLimit(); return 0; }
    if (scenario=="remote_queue") { testRemoteQueue(); return 0; }
    if (scenario=="remote_recovery") { testRemoteRecovery(); return 0; }
    if (scenario=="usb_backup_ack") { testUsbBackupAck(); return 0; }
    if (scenario=="usb_backup_legacy") { testUsbBackupLegacy(false); return 0; }
    if (scenario=="usb_backup_remote_legacy") { testUsbBackupLegacy(true); return 0; }
    if (scenario=="usb_backup_repair") { testUsbBackupRepair(); return 0; }
    if (scenario=="gateway_recovery_config_atomic") { testGatewayRecoveryConfigAtomic(); return 0; }
    if (scenario.find("hold_")==0) {
        testReplacement(scenario);
        return 0;
    }
    if (scenario.find("release_")==0) {
        testRelease(scenario);
        return 0;
    }
    expectStatus("none");
    if (scenario=="first") {
        save(); assert(!configstore::trialPending() && configstore::awaitingUsbConfirmation());
        assert(configstore::begin()); expectStatus("saved");
        assert(configstore::confirmTrial() && configstore::begin()); expectStatus("confirmed");
    } else if (scenario=="wire") {
        send(digest+"aaaa"); expect("CFG:ERR "+id+" invalid_hash");
        send(std::string(64,'f')); expect("CFG:ERR "+id+" hash_mismatch");
        send(digest, id+"F"); expect("CFG:ERR invalid_request");
        send(digest,id+" unexpected"); expect("CFG:ERR "+id+" invalid_request");
        assert(!configstore::exists() && !restarted);
    } else if (scenario=="missing_metadata" || scenario=="bad_metadata") {
        oldConfig();
        if (scenario=="missing_metadata") disk["/config.trial"].clear();
        else disk["/config.trial"][1]='x';
        assert(configstore::begin() && active()=="old");
        handleConfigStatus(); expect("CFG:ERR status_unavailable");
        save();
        assert(configstore::trialPending() && configstore::revertTrial("network_timeout"));
        assert(active()=="old"); expectStatus("reverted","network_timeout");
    } else {
        oldConfig();
        if (scenario=="skip_final") {
            failRename("/config.trial",1);
            send(digest); expect("CFG:ERR "+id+" save_interrupted");
            assert(restarted && active()=="new" && configstore::begin());
            expectStatus("unconfirmed","save_interrupted");
            return 0;
        }
        if (scenario=="failed_before_save") {
            failRename("/config.json");
            send(digest); expect("CFG:ERR "+id+" flash_write_failed");
            assert(!restarted && active()=="old" && configstore::begin());
            expectStatus("none"); return 0;
        }
        if (scenario=="same_bytes_restore") {
            disk["/config.json"]={'n','e','w'};
        }
        save(); assert(configstore::trialPending() && configstore::begin());
        expectStatus("saved");
        if (scenario=="reboot_confirm") {
            assert(configstore::confirmTrial() && configstore::begin() && !configstore::trialPending());
            expectStatus("confirmed");
            send(digest); expect("CFG:ERR "+id+" operation_id_used"); assert(!restarted);
            assert(configstore::begin()); expectStatus("confirmed");
        } else if (scenario=="rollback") {
            assert(configstore::revertTrial("network_timeout") && configstore::begin());
            assert(!configstore::trialPending() && active()=="old"); expectStatus("reverted","network_timeout");
        } else if (scenario=="restore_failure") {
            failRename("/config.json");
            assert(!configstore::revertTrial("network_timeout") && configstore::begin());
            assert(active()=="new"); expectStatus("unconfirmed","restore_failed");
        } else if (scenario=="lost_restore_outcome") {
            failRename("/config.trial",1);
            assert(configstore::revertTrial("network_timeout") && active()=="old");
            assert(configstore::begin()); expectStatus("reverted","network_timeout");
        } else if (scenario=="same_bytes_restore") {
            failRename("/config.trial",0,2);
            assert(configstore::revertTrial("network_timeout") && active()=="new");
            assert(!configstore::receiptAvailable() && configstore::begin() && !configstore::trialPending());
            expectStatus("unconfirmed","restore_unconfirmed");
        } else if (scenario=="hash_mismatch") {
            disk["/config.json"]={'o','l','d'};
            assert(configstore::begin() && !configstore::awaitingUsbConfirmation());
            expectStatus("unconfirmed","stored_hash_mismatch");
            assert(configstore::confirmTrial()); expectStatus("unconfirmed","stored_hash_mismatch");
        } else if (scenario=="network_replace") {
            bool guarded=false;
            assert(!configstore::saveCandidate("other",5,nullptr,guarded) && guarded);
            assert(configstore::begin() && active()=="other");
            expectStatus("unconfirmed","config_replaced");
            assert(configstore::revertTrial("network_timeout") && active()=="old");
            expectStatus("unconfirmed","config_replaced");
        } else assert(false);
    }
}
'''


class UsbConfigReceiptTests(unittest.TestCase):
    def test_persisted_usb_lifecycle(self):
        arduino_json = SRC.parent / '.pio/libdeps/atom-lite/ArduinoJson/src'
        if not (arduino_json / 'ArduinoJson.h').is_file():
            self.skipTest('ArduinoJson de PlatformIO no disponible')
        commission = (SRC / "commission.cpp").read_text()
        handlers = (commission[commission.index("bool sha256("):commission.index("void handleHello(")]
                    + commission[commission.index("bool lowerHex("):commission.index("void handleDel(")]
                    + commission[commission.index("void handleConfigBackup("):commission.index("bool remoteBackupDevice(")])
        fs = FS.replace("inline bool short_write=false;", """
#include <nvs.h>
inline bool short_write=false;
inline bool fail_held_open=false, fail_pending_read=false;
inline bool mount_fails=false;
inline unsigned format_calls=0;
inline std::string fail_target;
inline unsigned fail_count=0, skip_renames=0;""").replace(
            "int read(uint8_t*", "int read() { uint8_t n; return read(&n,1) ? n : -1; }\n    size_t read(uint8_t*"
        ).replace(
            "return File(name,*mode=='w' || disk.count(name),*mode=='w');", """
        if (*mode=='w' && std::string(name)=="/config.replacement.tmp") {
            assert(nvs_held && nvs_latch==1);
            if (fail_held_open) return File(name,false,false);
        }
        if (*mode=='w' && std::string(name)=="/config.release.tmp")
            assert(nvs_held && nvs_release_record.size()>8 && nvs_release_record[7]=='1');
        if (*mode=='r' && fail_pending_read && std::string(name)=="/config.next.at") return File(name,false,false);
        return File(name,*mode=='w' || disk.count(name),*mode=='w');
        """).replace("struct FS {", """struct FS {
    bool begin(bool format){if(format){++format_calls;return true;}return !mount_fails;}
    bool remove(const char* name){return disk.erase(name)>0;}""").replace("disk[b]=disk[a];", """
        if (!disk.count(a)) return false;
        if (fail_target==b && fail_count) {
            if (skip_renames) --skip_renames;
            else { --fail_count; return false; }
        }
        disk[b]=disk[a];""")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "mbedtls").mkdir()
            (root / "mbedtls" / "md.h").write_text(HASH)
            (root / "nvs.h").write_text(NVS)
            (root / "Arduino.h").write_text("#pragma once\n#include <cstddef>\n#include <cstdint>\n"
                                            "#include <cstdio>\n#include <cstdlib>\n#include <cstring>\n"
                                            "inline uint32_t millis(){return 100;}\n")
            (root / "LittleFS.h").write_text(fs)
            (root / "esp_partition.h").write_text(r'''
#pragma once
#include <cstddef>
#include <cstring>
constexpr int ESP_PARTITION_TYPE_DATA=1, ESP_PARTITION_SUBTYPE_DATA_SPIFFS=2, ESP_OK=0;
struct esp_partition_t { size_t size; };
inline bool flash_read_fails=false;
inline unsigned char flash_last_byte=0xFF;
inline const esp_partition_t* esp_partition_find_first(int,int,const char*) {
    static const esp_partition_t partition{1025};
    return &partition;
}
inline int esp_partition_read(const esp_partition_t* partition,size_t offset,void* data,size_t length) {
    if (flash_read_fails || offset+length>partition->size) return -1;
    memset(data,0xFF,length);
    if (length && offset+length==partition->size) static_cast<unsigned char*>(data)[length-1]=flash_last_byte;
    return ESP_OK;
}
''')
            (root / "stored_config_upgrade.h").write_text(
                "namespace storedconfig { inline void normalize(char*&,size_t&) {} }")
            shutil.copyfile(SRC / "configstore.cpp", root / "configstore.cpp")
            limit = next(line for line in commission.splitlines() if 'kMaxConfigLen' in line and 'constexpr' in line)
            (root / "test.cpp").write_text(HARNESS.replace("// USB_HANDLERS", handlers).replace("// USB_LIMIT", limit))
            executable = root / "test"
            crypto = [] if sys.platform == "darwin" else ["-lcrypto"]
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", temporary,
                            "-I", str(SRC), "-I", str(arduino_json), str(root / "configstore.cpp"), str(root / "test.cpp"),
                            str(SRC / 'cfgota.cpp'), *crypto, "-o", str(executable)], check=True)
            digest = hashlib.sha256(b"new").hexdigest()
            for scenario in ("first", "wire", "usb_limit", "mesh_limit", "reboot_confirm", "rollback", "restore_failure",
                             "lost_restore_outcome", "same_bytes_restore", "missing_metadata", "bad_metadata",
                             "skip_final", "failed_before_save", "hash_mismatch", "network_replace",
                             "blank_storage", "unreadable_storage", "used_storage",
                             "hold_first", "hold_configured", "hold_rename_cut", "hold_partial",
                             "hold_mismatch", "hold_corrupted", "hold_latch_before_littlefs",
                             "hold_entries_lost", "hold_nvs_commit_uncertain", "hold_nvs_unavailable",
                             "hold_nvs_corrupted", "release_no_intent", "release_exact", "release_rename_cut",
                             "release_after_rename", "release_applied_commit_cut", "release_latch_cut",
                             "release_lost_data", "release_next_hold_cut", "release_intent_write_failed",
                             "release_timer_unreadable", "remote_queue", "remote_recovery", "usb_backup_ack",
                             "usb_backup_legacy", "usb_backup_remote_legacy", "usb_backup_repair",
                             "gateway_recovery_config_atomic"):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(executable), scenario, digest], check=True)
