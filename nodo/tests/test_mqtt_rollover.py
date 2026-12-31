"""Ensaya la promoción atómica de la identidad con fallos controlados de LittleFS."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_mqtt_status import ARDUINO

SRC = Path(__file__).resolve().parents[1] / "src"

STORAGE = r'''
#pragma once
#include <Arduino.h>
#include <algorithm>
#include <map>
inline std::map<std::string, std::string> files, preferences;
inline std::string fail_rename_to;
inline bool fail_preference_remove = false;
struct File {
    std::string* content = nullptr;
    size_t offset = 0;
    explicit operator bool() const { return content != nullptr; }
    size_t size() const { return content->size(); }
    void close() {}
    void flush() {}
    int read() { return offset < size() ? uint8_t((*content)[offset++]) : -1; }
    size_t readBytes(char* out, size_t n) {
        n = std::min(n, size() - offset);
        std::memcpy(out, content->data() + offset, n);
        offset += n;
        return n;
    }
    size_t write(const uint8_t* from, size_t n) {
        content->append(reinterpret_cast<const char*>(from), n);
        return n;
    }
    size_t write(uint8_t value) { return write(&value, 1); }
};
struct FileSystem {
    File open(const char* path, const char* mode) {
        if (*mode == 'w') {
            auto& value = files[path];
            value.clear();
            return {&value};
        }
        const auto it = files.find(path);
        return it == files.end() ? File{} : File{&it->second};
    }
    bool exists(const char* path) { return files.count(path); }
    bool remove(const char* path) { return files.erase(path); }
    bool rename(const char* from, const char* to) {
        if (fail_rename_to == to || !exists(from)) return false;
        files[to] = files[from];
        files.erase(from);
        return true;
    }
};
inline FileSystem LittleFS;
struct Preferences {
    bool begin(const char*, bool) { return true; }
    void end() {}
    bool isKey(const char* key) { return preferences.count(key); }
    size_t getBytesLength(const char* key) { return isKey(key) ? preferences.at(key).size() : 0; }
    size_t getBytes(const char* key, void* out, size_t len) {
        if (!isKey(key) || preferences.at(key).size() != len) return 0;
        std::memcpy(out, preferences.at(key).data(), len);
        return len;
    }
    size_t putBytes(const char* key, const void* data, size_t len) {
        preferences[key].assign(static_cast<const char*>(data), len);
        return len;
    }
    size_t putString(const char* key, const String& value) { return putBytes(key, value.c_str(), value.length()); }
    String getString(const char* key, const char* fallback) { return isKey(key) ? preferences.at(key).c_str() : fallback; }
    bool remove(const char* key) { return !fail_preference_remove && preferences.erase(key); }
    bool clear() { preferences.clear(); return true; }
};
'''

DRIVER = r'''
#include <Arduino.h>
#include <LittleFS.h>
#include <cassert>
#include "device_identity.h"
#include "mqtt_credentials.h"
#include "mqtt_identity.h"
#include "mqtt_public_ca_file.h"
#include "configstore.h"
#include "replacement_candidate.h"
#include <cstdlib>

// La renovación debe completarse sin iniciar la sustitución física del equipo.
namespace configstore { ReplacementState replacementState() { std::abort(); } }
namespace replacement { bool replacementRandom(std::uint8_t*, std::size_t) { std::abort(); } }

uint32_t now_ms = 0;
std::string last_command;
constexpr uint32_t now = 1800000000;
constexpr const char* uid = "112233445566";
constexpr const char* deployment = "1122334455ee";
constexpr const char* host = "broker.example.test";
constexpr const char* active = "/mqtt-identity.json";
constexpr const char* pending = "/mqtt-identity.next.json";
constexpr const char* renewal_request = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
namespace deviceid {
bool ready() { return true; }
void text(const uint8_t*, size_t length, char* out) { assert(length == 6); std::strcpy(out, uid); }
}
namespace mqttcredentials {
bool makeRequest(std::string& key, const std::string& device, Random, void*, std::string& csr) {
    csr = "csr";
    return key == "key" && device == uid;
}
std::string privatePem(const std::string& key) { return key; }
bool verify(const std::string& leaf, const std::string& issuer, const std::string& server,
            const std::string& device, const std::string& key, uint64_t epoch, CertificateInfo& info) {
    const bool rotated = leaf == "future" && issuer == "new-issuer";
    if ((!rotated && ((leaf != "first" && leaf != "next") || issuer != "issuer")) ||
        (server != "ca" && server != "new-ca") || device != uid || key != "key") return false;
    info.not_after = now + (rotated ? 3 : leaf == "first" ? 1 : 2) * 86400;
    info.fingerprint.assign(64, rotated ? '3' : leaf == "first" ? '1' : '2');
    return epoch < info.not_after;
}
bool verifyRootTransition(const std::string& old, const std::string& upcoming, const std::string& chain,
                          const std::string& scope, const RootTransition& proof, uint64_t epoch) {
    return old == "issuer" && upcoming == "new-issuer" && chain == "next" && scope == deployment &&
        proof.deployment == deployment && proof.previous == std::string(64, 'a') &&
        proof.next == std::string(64, 'b') && proof.signature == "valid" && epoch < proof.valid_until;
}
std::string serverRootFingerprint(const std::string& root,uint64_t) {
    if (root == "old-public") return std::string(64,'a');
    if (root == "new-public") return std::string(64,'b');
    if (root == "third-public") return std::string(64,'c');
    return {};
}
std::string selectServerRoot(const std::string& root,const std::string& expected,uint64_t now) {
    return serverRootFingerprint(root, now) == expected ? root : std::string{};
}
uint64_t renewalAt(uint64_t) { return now; }
}

std::string document(const char* certificate, const char* server = "ca", const char* address = host) {
    JsonDocument value;
    value["device_uid"] = uid;
    value["deployment_id"] = deployment;
    value["purpose"] = "supernode_mqtt";
    value["request_id"] = renewal_request;
    value["certificate"] = certificate;
    value["issuer_root"] = "issuer";
    value["server_time"] = now;
    value["broker"]["server_ca"] = server;
    value["broker"]["host"] = address;
    value["broker"]["port"] = 8883;
    std::string output;
    serializeJson(value, output);
    return output;
}

void stage(const char* certificate, bool usb, const char* server = "ca") {
    const auto value = document(certificate, server);
    assert(mqttidentity::stage(value.data(), value.size(), usb));
}

int main() {
    using namespace mqttidentity;
    preferences["private_key"] = std::string(uid) + "key";
    preferences["usb_request"] = renewal_request;
    stage("first", true);
    Bundle first;
    std::string key;
    assert(load(deployment, host, 8883, now, true, first, key) == LoadResult::READY);
    assert(first.initial && first.slot == 0 && key == "key");
    assert(!connected(first.attempt));
    assert(uploaded(first.attempt) && connected(first.attempt));
    assert(!LittleFS.exists(pending) && !preferences.count("usb_request"));
    const std::string baseline = files.at(active);

    for (const auto& bad : {std::string("not-json"), document("next", "ca", "wrong.example.test"), baseline}) {
        files[pending] = bad;
        Bundle rejected;
        assert(load(deployment, host, 8883, now, true, rejected, key) == LoadResult::INVALID);
        assert(renewalDue(now) && files.at(pending) == bad && files.at(active) == baseline);
        assert(load(deployment, host, 8883, now, false, rejected, key) == LoadResult::READY);
        assert(rejected.certificate == "first" && !rejected.attempt.pending);
    }

    preferences["request_id"] = renewal_request;
    preferences["usb_request"] = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    stage("next", false);
    assert(!renewalDue(now));
    Bundle original;
    assert(load(deployment, host, 8883, now, true, original, key) == LoadResult::READY);
    assert(!original.initial && original.slot == 1 && !original.uploaded);
    const auto candidate = files.at(pending);
    fail_rename_to = pending;
    assert(!uploaded(original.attempt) && files.at(pending) == candidate && files.at(active) == baseline);
    fail_rename_to.clear();
    assert(uploaded(original.attempt));

    stage("next", false, "new-ca");
    assert(!connected(original.attempt) && !uploaded(original.attempt) && files.at(active) == baseline);
    Bundle replacement, current;
    assert(load(deployment, host, 8883, now, true, replacement, key) == LoadResult::READY);
    assert(replacement.attempt.token != original.attempt.token && !replacement.uploaded);
    assert(uploaded(replacement.attempt));
    fail_rename_to = active;
    assert(!connected(replacement.attempt) && files.at(active) == baseline && LittleFS.exists(pending));
    assert(preferences.at("request_id") == renewal_request);
    deferPending(replacement.attempt);
    assert(load(deployment, host, 8883, now, false, current, key) == LoadResult::READY && connected(current.attempt));
    JsonDocument result;
    status(result.to<JsonObject>());
    assert(result["state"] == "renewal_failed" && result["fingerprint"] == std::string(64, '1'));
    assert(LittleFS.exists(pending) && files.at(active) == baseline);
    fail_rename_to.clear();
    fail_preference_remove = true;
    assert(connected(replacement.attempt));
    assert(!LittleFS.exists(pending) && preferences.at("request_id") == renewal_request);
    assert(preferences.at("usb_request") == "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb");
    assert(preferences.at("private_key") == std::string(uid) + "key");
    status(result.to<JsonObject>());
    assert(result["state"] == "connected" && result["fingerprint"] == std::string(64, '2'));
    std::string csr;
    assert(!request(csr) && csr.empty() && preferences.at("request_id") == renewal_request);
    fail_preference_remove = false;
    assert(request(csr) && csr == "csr" && !preferences.count("request_id"));
    assert(requestId() != renewal_request && preferences.at("usb_request") == "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb");
    assert(load(deployment, host, 8883, now+172800, false, replacement, key) == LoadResult::INVALID);
    JsonDocument rotated;
    assert(!deserializeJson(rotated, document("future")));
    rotated["request_id"] = requestId();
    rotated["issuer_root"] = "new-issuer";
    std::string unapproved;
    serializeJson(rotated, unapproved);
    assert(!mqttidentity::stage(unapproved.data(), unapproved.size(), false));
    auto transition = rotated["issuer_root_transition"].to<JsonObject>();
    transition["deployment_id"] = deployment;
    transition["previous_root"] = std::string(64, 'a');
    transition["next_root"] = std::string(64, 'b');
    transition["signature"] = "valid";
    transition["valid_until"] = now + 60;
    std::string approved;
    serializeJson(rotated, approved);
    auto old_active = files.at(active);
    assert(mqttidentity::stage(approved.data(), approved.size(), false));
    assert(load(deployment, host, 8883, now + 60, true, replacement, key) == LoadResult::INVALID);
    assert(files.at(active) == old_active);
    assert(load(deployment, host, 8883, now + 30, true, replacement, key) == LoadResult::READY);
    assert(uploaded(replacement.attempt) && connected(replacement.attempt));
    assert(load(deployment, host, 8883, now + 61, false, replacement, key) == LoadResult::READY);
    assert(replacement.certificate == "future");
    PublicTrust public_material;
    public_material.request_id.assign(32, '4');
    public_material.device_uid = uid;
    public_material.deployment = deployment;
    public_material.candidate_fingerprint.assign(64,'a');
    public_material.next_root_fingerprint.assign(64,'b');
    public_material.old_ca = "old-public";
    public_material.next_ca = "new-public";
    public_material.expires_at = now + 300;
    public_material.probe_port = 9443;
    assert(!stagePublicTrust(public_material, "new-public", now));
    assert(stagePublicTrust(public_material, "old-public", now));
    assert(publicTrust().state == TrustState::STAGED && files.count("/mqtt-public-trust.json"));
    assert(publicTrustInProgress(now) && !publicTrustInProgress(now + 300));
    assert(!recordPublicTrust(public_material.request_id, TrustState::PREPARED, std::string(64, '3')));
    assert(recordPublicTrust(public_material.request_id, TrustState::PROBED, std::string(64, '3')));
    assert(!recordPublicTrust(public_material.request_id, TrustState::PREPARED, std::string(64, '4')));
    assert(recordPublicTrust(public_material.request_id, TrustState::PREPARED, std::string(64, '3')));
    assert(publicTrust().old_ca == "old-public" && publicTrust().next_ca == "new-public");
    constexpr auto trust_file = "/mqtt-public-trust.json";
    auto next_rotation = public_material;
    next_rotation.request_id.assign(32, '5');
    next_rotation.next_ca = "third-public";
    next_rotation.next_root_fingerprint.assign(64, 'c');
    next_rotation.expires_at = now + 600;
    fail_rename_to = trust_file;
    assert(!stagePublicTrust(next_rotation, "old-public", now + 300));
    assert(publicTrust().request_id == public_material.request_id && publicTrust().retired_ca_file.empty());
    fail_rename_to.clear();
    assert(stagePublicTrust(next_rotation, "old-public", now + 300));
    const auto retired = mqttcredentials::publicCaFile("new-public");
    assert(mqttcredentials::isPublicCaFile(retired) && publicTrust().retired_ca_file == retired);
    JsonDocument local;
    assert(!deserializeJson(local, files.at(trust_file)) && local["retired_ca_file"] == retired);
    assert(!acknowledgeRetiredPublicCa(public_material.request_id, retired));
    assert(!acknowledgeRetiredPublicCa(next_rotation.request_id, "ml-client-0.pem"));
    fail_rename_to = trust_file;
    assert(!acknowledgeRetiredPublicCa(next_rotation.request_id, retired) && publicTrust().retired_ca_file == retired);
    fail_rename_to.clear();
    auto reuse = public_material;
    reuse.request_id.assign(32, '6');
    reuse.expires_at = now + 900;
    assert(stagePublicTrust(reuse, "old-public", now + 600));
    const auto retired_third = mqttcredentials::publicCaFile("third-public");
    assert(publicTrust().retired_ca_file == retired_third && publicTrust().next_ca == "new-public");
    assert(acknowledgeRetiredPublicCa(reuse.request_id, retired_third));
    assert(publicTrust().retired_ca_file.empty());
}
'''


@unittest.skipUnless(os.environ.get("MODULINKR_TEST_MBEDTLS"), "mbedTLS nativo de pruebas no configurado")
class MqttRolloverTests(unittest.TestCase):
    def test_transaction_keeps_active_material_and_rejects_a_changed_candidate(self):
        dependency = Path(os.environ["MODULINKR_TEST_MBEDTLS"])
        with tempfile.TemporaryDirectory(prefix="modulinkr-mqtt-rollover-") as directory:
            root = Path(directory)
            arduino = ARDUINO.replace("inline uint32_t millis()", "inline void delay(uint32_t) {}\ninline uint32_t millis()")
            arduino = arduino.replace("    unsigned length() const", "    void operator+=(char c) { s += c; }\n    unsigned length() const")
            (root / "Arduino.h").write_text(arduino)
            (root / "LittleFS.h").write_text(STORAGE)
            (root / "Preferences.h").write_text('#include "LittleFS.h"\n')
            (root / "freertos").mkdir()
            (root / "freertos/FreeRTOS.h").write_text("#pragma once\nconstexpr unsigned portMAX_DELAY = 0;\nconstexpr unsigned pdTRUE = 1;\n")
            (root / "freertos/semphr.h").write_text(
                "#pragma once\nusing SemaphoreHandle_t = void*;\ninline int xSemaphoreTake(SemaphoreHandle_t, unsigned) { return 1; }\n"
                "inline void xSemaphoreGive(SemaphoreHandle_t) {}\ninline SemaphoreHandle_t xSemaphoreCreateMutex() { static int mutex; return &mutex; }\n")
            (root / "bootloader_random.h").write_text("inline void bootloader_random_enable() {}\ninline void bootloader_random_disable() {}\n")
            (root / "esp_system.h").write_text("#include <cstring>\ninline void esp_fill_random(void* out, size_t len) { std::memset(out, 0xab, len); }\n")
            (root / "esp_task_wdt.h").write_text("constexpr int ESP_OK = 0;\ninline int esp_task_wdt_status(void*) { return ESP_OK; }\ninline void esp_task_wdt_reset() {}\n")
            (root / "test.cpp").write_text(DRIVER)
            executable = root / "test"
            includes = SRC.parent / ".pio/libdeps/atom-lite/ArduinoJson/src"
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                "-I", str(root), "-I", str(SRC), "-I", str(includes), "-I", str(dependency / "include"),
                str(root / "test.cpp"), str(SRC / "mqtt_identity.cpp"),
                str(dependency / "library/libmbedcrypto.a"), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)
