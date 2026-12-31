from identity_fixture import CPP as IDENTITY_CPP
"""Prueba el servicio real con reloj y módem simulados, sin compilar para ESP32."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SRC = Path(__file__).resolve().parents[1] / "src"

ARDUINO = r'''
#pragma once
#include <cstdint>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
extern uint32_t now_ms;
inline uint32_t millis() { return now_ms; }
class String {
    std::string s;
public:
    String(const char* p = "") : s(p) {}
    String(std::string p) : s(p) {}
    unsigned length() const { return s.size(); }
    const char* c_str() const { return s.c_str(); }
    int indexOf(const char* p) const {
        auto i = s.find(p); return i == s.npos ? -1 : int(i);
    }
    int indexOf(char p, unsigned start = 0) const {
        auto i = s.find(p, start); return i == s.npos ? -1 : int(i);
    }
    bool startsWith(const char* p) const { return s.rfind(p, 0) == 0; }
    bool concat(char c) { s += c; return true; }
    String substring(unsigned a, unsigned b) const { return s.substr(a, b-a); }
    void trim() {
        auto a = s.find_first_not_of(" \r\n\t");
        auto b = s.find_last_not_of(" \r\n\t");
        s = a == s.npos ? "" : s.substr(a, b-a+1);
    }
    bool operator==(const char* p) const { return s == p; }
};
class Stream { public: int available() { return 0; } int read() { return -1; } };
extern std::string last_command;
inline std::string serial_logs;
class HardwareSerial : public Stream {
public:
#ifdef NBIOT_SETUP_TEST
    std::string reply;
    int available() const { return reply.size(); }
    int read() { int c = reply.at(0); reply.erase(0, 1); return c; }
    void println(const char* p);
#else
    void println(const char* p) { last_command = p; }
#endif
#ifdef NBIOT_CAPTURE_LOGS
    size_t write(const uint8_t* bytes, size_t n) { serial_logs.append(reinterpret_cast<const char*>(bytes), n); return n; }
#else
    size_t write(const uint8_t*, size_t n) { return n; }
#endif
    template<class... T> void printf(const char*, T...) {}
};
inline HardwareSerial Serial;
'''

FREERTOS = r'''
#pragma once
#include <cstddef>
#include <cstdint>
#include <cassert>
#include "mqtt_identity.h"
#include <cstring>
#include <deque>
#include <vector>
using TaskHandle_t = void*;
using QueueHandle_t = void*;
using BaseType_t = int;
constexpr int pdPASS = 1, pdTRUE = 1;
inline uint32_t pdMS_TO_TICKS(uint32_t ms) { return ms; }
inline void vTaskDelay(uint32_t) {}
inline unsigned modem_tasks = 0;
inline int xTaskCreatePinnedToCore(void (*entry)(void*), const char*, int, void* argument, int,
                                   TaskHandle_t*, int core) {
    assert(entry && argument && core == 0);
    ++modem_tasks;
    return pdPASS;
}
struct QueueFixture {
    size_t capacity;
    size_t item_size;
    std::deque<std::vector<uint8_t>> items;
};
inline QueueHandle_t xQueueCreate(size_t capacity, size_t item_size) {
    return new QueueFixture{capacity, item_size, {}};
}
inline void vQueueDelete(QueueHandle_t handle) { delete static_cast<QueueFixture*>(handle); }
inline bool (*take_item)(void*) = nullptr;
inline int (*send_item)(const void*) = nullptr;
inline unsigned uxQueueMessagesWaiting(QueueHandle_t handle) {
    return static_cast<QueueFixture*>(handle)->items.size();
}
inline unsigned uxQueueSpacesAvailable(QueueHandle_t handle) {
    const auto& queue = *static_cast<QueueFixture*>(handle);
    return queue.capacity - queue.items.size();
}
inline int xQueueReceive(QueueHandle_t handle, void* out, uint32_t timeout) {
    assert(timeout == 0);
    if (take_item) return take_item(out);
    if (!handle) return 0;
    auto& queue = *static_cast<QueueFixture*>(handle);
    if (queue.items.empty()) return 0;
    std::memcpy(out, queue.items.front().data(), queue.item_size);
    queue.items.pop_front();
    return pdTRUE;
}
inline int xQueueSend(QueueHandle_t handle, const void* item, uint32_t timeout) {
    assert(timeout == 0 && handle);
    if (send_item) return send_item(item);
    auto& queue = *static_cast<QueueFixture*>(handle);
    if (queue.items.size() == queue.capacity) return 0;
    const auto* data = static_cast<const uint8_t*>(item);
    queue.items.emplace_back(data, data + queue.item_size);
    return pdTRUE;
}

'''

HARNESS = r'''
#include <Arduino.h>
#include <cassert>
#include <deque>
#include "../../shared/diagnostic_log.h"
#define private public
#include "nbiot_service.h"
#undef private

uint32_t now_ms = 0;
inline void delay(uint32_t ms) { now_ms += ms; }
std::string last_command;
std::string signal_response = "+CSQ: 16,99\r\nOK\r\n";
std::deque<std::pair<std::string, std::string>> script;
constexpr int MBEDTLS_MD_SHA256 = 1;
int digest_requests = 0;
const int* mbedtls_md_info_from_type(int type) {
    assert(type == MBEDTLS_MD_SHA256);
    return &MBEDTLS_MD_SHA256;
}
int mbedtls_md(const int*, const uint8_t* input, size_t size, uint8_t* digest) {
    const std::string value(reinterpret_cast<const char*>(input), size);
    assert(value == "0000000000000000001" || value.rfind("{\"samples\":[", 0) == 0);
    ++digest_requests;
    for (unsigned i = 0; i < 32; ++i) digest[i] = uint8_t(64+i);
    return 0;
}
void HardwareSerial::println(const char* command) {
    last_command = command;
    reply.clear();
    if (last_command == "AT+CEREG?" || last_command == "AT+CMQTTDISC?") return;
    if (last_command == "AT+CSQ") { reply = signal_response; return; }
    assert(!script.empty() && script.front().first == command);
    reply = script.front().second;
    script.pop_front();
}
constexpr uint32_t kReadChunkDelayMs = 5;
String response;
String registration_response = "+CEREG: 0,1\r\nOK\r\n";
unsigned queries = 0, connections = 0, publications = 0, resets = 0;
unsigned registration_queries = 0;
bool connect_ok = true, publish_ok = true;
enum class RolloverFailure { NONE, VALIDATION, MATERIAL, UPLOAD, START, CONNECT, APPLICATION, IDENTITY, COMMIT };
RolloverFailure rollover_failure = RolloverFailure::NONE;
bool candidate_available = false, active_available = true;
bool modem_candidate = false;
unsigned candidate_attempts = 0, active_attempts = 0, promotions = 0, deferrals = 0;
unsigned search_timeouts = 0, confirmed_deliveries = 0, recovery_checks = 0;
bool restoration_pending = false, restoration_available = false;
unsigned restoration_attempts = 0;
bool OperatorRecovery::waitBeforeUart() { ++recovery_checks; return false; }
bool OperatorRecovery::resume(Nbiot&) {
    ++recovery_checks;
    if (!restoration_pending) return true;
    assert(last_command == "AT+CPIN?");
    ++restoration_attempts;
    if (!restoration_available) return false;
    restoration_pending = false;
    return true;
}
bool recovery_transport_requested = false, recovery_transport_connected = false;
unsigned recovery_transport_finishes = 0;
bool OperatorRecovery::onSearchTimeout(Nbiot&, const uint8_t*) {
    ++search_timeouts;
    return recovery_transport_requested;
}
void OperatorRecovery::finishTransportCheck(Nbiot&, bool connected) {
    assert(recovery_transport_requested);
    ++recovery_transport_finishes;
    recovery_transport_connected = connected;
}
void OperatorRecovery::confirmedDelivery(Nbiot&, const uint8_t* deployment) {
    assert(deployment && deployment[0] == 255);
    ++confirmed_deliveries;
}
using M = Nbiot::MqttState;
using S = NbiotService::State;
using R = Nbiot::CeregStatus;

void drain(Stream&) {}
void Nbiot::pollMessages() { while (uart_ && uart_->available()) readByte(); }
int Nbiot::readByte() { return uart_->read(); }
unsigned application_subscriptions = 0;
bool Nbiot::mqttSubscribe(const char*) {
    ++application_subscriptions;
    return !modem_candidate || rollover_failure != RolloverFailure::APPLICATION;
}
String Nbiot::readResponse(uint32_t, const char*) {
    if (last_command == "AT+CEREG?") {
        ++registration_queries; return registration_response;
    }
    ++queries; return response;
}
bool Nbiot::begin(HardwareSerial& uart, int8_t, int8_t, uint32_t) {
    uart_ = &uart; return true;
}
const char* Nbiot::ceregToString(CeregStatus) { return "registered"; }
std::string modem_public_ca;
std::vector<std::pair<uint16_t,std::string>> public_connects;
bool production_uses_new_ca = false, canary_reachable = true;
bool Nbiot::mqttReset() { ++resets; modem_candidate = false; modem_public_ca.clear(); return true; }
bool cleanup_succeeds = true;
unsigned cleanup_attempts = 0;
bool Nbiot::removeRetiredPublicAuthority(const std::string&, bool stopped) {
    assert(stopped);
    ++cleanup_attempts;
    return cleanup_succeeds;
}
bool Nbiot::mqttBegin(const char*, bool, uint8_t) { return !modem_candidate || rollover_failure != RolloverFailure::START; }
bool Nbiot::mqttConnect(const char*, uint16_t port, uint16_t keepalive, bool,
                         const char*, const char*) {
    assert(keepalive == 300); ++connections;
    if (!modem_public_ca.empty()) {
        public_connects.emplace_back(port,modem_public_ca);
        if (port == 9443) return canary_reachable && modem_public_ca == "new-ca";
        return modem_public_ca == (production_uses_new_ca ? "new-ca" : "old-ca");
    }
    return connect_ok && (!modem_candidate || rollover_failure != RolloverFailure::CONNECT);
}
std::vector<std::string> sent_topics;
bool Nbiot::mqttPublish(const char* topic, const char*, uint8_t qos) {
    assert(qos == 1);
    ++publications;
    if (publish_ok && topic) sent_topics.emplace_back(topic);
    return publish_ok;
}
constexpr uint32_t initial_epoch = 1800000000;
uint32_t node_epoch = initial_epoch, ntp_epoch = 0, lora_during_ntp = 0;
uint32_t Nbiot::ntpSync(const char*) {
    if (lora_during_ntp) node_epoch = lora_during_ntp;
    return ntp_epoch;
}
namespace nodeclock {
bool synced() { return node_epoch != 0; }
void sync(uint32_t epoch) { if (epoch) node_epoch = epoch; }
void syncIfUnset(uint32_t epoch) { if (!node_epoch) node_epoch = epoch; }
uint32_t epochNow() { return node_epoch; }
}
bool Nbiot::loadClientIdentity(const char*, const char*, const char*, const char*, unsigned, bool, IdentityFiles files) {
    modem_candidate = files != IdentityFiles::ACTIVE;
    return !modem_candidate || rollover_failure != RolloverFailure::MATERIAL;
}
bool Nbiot::loadPublicServerAuthority(const char* ca) { modem_public_ca = ca; return true; }
namespace mqttcredentials {
std::string serverRootFingerprint(const std::string& ca,uint64_t) {
    return ca == "new-ca" ? std::string(64,'b') : std::string{};
}
}
uint32_t modem_epoch = 0;
bool Nbiot::setClock(uint32_t epoch) {
    modem_epoch = epoch;
    return epoch != 0;
}
namespace mqttidentity {
PublicTrust trust;
PublicTrust publicTrust() { return trust; }
bool acknowledgeRetiredPublicCa(const std::string& id, const std::string& filename) {
    assert(id == trust.request_id && filename == trust.retired_ca_file);
    trust.retired_ca_file.clear();
    return true;
}
bool recordPublicTrust(const std::string& id, TrustState state, const std::string& fingerprint) {
    assert(id == trust.request_id && fingerprint == std::string(64,'a'));
    trust.state = state;
    return true;
}
LoadResult load(const char*, const char*, uint16_t, uint32_t, bool pending, Bundle& bundle, std::string& key,
                const std::string&) {
    if (pending) {
        ++candidate_attempts;
        if (!candidate_available) return LoadResult::MISSING;
        if (rollover_failure == RolloverFailure::VALIDATION) return LoadResult::INVALID;
    } else {
        ++active_attempts;
        if (!active_available) return LoadResult::MISSING;
    }
    bundle.attempt = {pending ? "pending" : "active", pending};
    bundle.initial = pending && !active_available;
    bundle.fingerprint.assign(64,'a');
    key = "test-identity-placeholder";
    return LoadResult::READY;
}
bool uploaded(const Attempt& attempt) { assert(attempt.pending); return rollover_failure != RolloverFailure::UPLOAD; }
bool connected(const Attempt& attempt) {
    if (!attempt.pending) return true;
    if (rollover_failure == RolloverFailure::COMMIT) return false;
    ++promotions;
    candidate_available = false;
    return true;
}
void deferPending(const Attempt& attempt) { assert(attempt.pending); ++deferrals; }
}
bool MqttIdentityTransport::connected(Nbiot&, const char*, uint8_t, const std::string&) {
    return !modem_candidate || rollover_failure != RolloverFailure::IDENTITY;
}
bool MqttIdentityTransport::receive(const char*, const char*) { return false; }
bool MqttIdentityTransport::tick(Nbiot&, uint32_t) { return false; }
bool catalog_authority_online = true;
const char* authorized_catalog = nullptr;
unsigned pending_catalog_checks = 0;
MqttIdentityTransport::Permission MqttIdentityTransport::custody(Nbiot&, const char* topic, const char*) {
    if (!catalog_authority_online && topic && strstr(topic, "/register/")
        && (!authorized_catalog || strcmp(topic, authorized_catalog))) {
        ++pending_catalog_checks;
        return Permission::PENDING;
    }
    return Permission::ALLOWED;
}

// DRIVER_QUERY

void queryOperator(Nbiot& modem) {
    Nbiot::OperatorStatus status;
    script = {{"AT+COPS?", "+CEREG: 2\r\n+COPS: 0\r\nOK\r\n"}};
    assert(modem.operatorStatus(status) && status.mode == 0 && status.plmn[0] == 0);
    char code[7];
    for (const char* plmn : {"00101", "001023"}) {
        script = {{"AT+COPS?", std::string("+COPS: 0,2,\"") + plmn + "\",9\r\nOK\r\n"}};
        assert(modem.servingPlmn(code) && strcmp(code, plmn) == 0 && script.empty());
    }
    const char* brand = "+COPS: 0,0,\"Test Carrier\",9\r\nOK\r\n";
    for (const char* cell : {"+CPSI: LTE,Online,001-02,unused\r\nOK\r\n",
                             "+CPSI:\r\n+CSCON: 1\r\nNB,Online,001-02,unused\r\nOK\r\n"}) {
        script = {{"AT+COPS?", brand}, {"AT+CPSI?", cell}};
        assert(modem.servingPlmn(code) && strcmp(code, "00102") == 0 && script.empty());
    }
    for (const char* cell : {"+CPSI: NO SERVICE\r\nOK\r\n", "+CPSI: NB,Offline,001-02\r\nOK\r\n",
                             "+CPSI: NB,Online,001-0x\r\nOK\r\n", "+CPSI:\r\nOK\r\n"}) {
        script = {{"AT+COPS?", brand}, {"AT+CPSI?", cell}};
        assert(!modem.servingPlmn(code) && !code[0] && script.empty());
    }
    for (const char* malformed : {"+COPS: 0,2,\"0010x\",9\r\nOK\r\n", "OK\r\n",
                                  "+COPS: 0\r\n+COPS: 1\r\nOK\r\n", "+COPS: 0\r\nERROR\r\n"}) {
        script = {{"AT+COPS?", malformed}};
        assert(!modem.operatorStatus(status) && script.empty());
    }
    uint8_t fingerprint[16]{};
    for (const char* card : {"+QCICCID: 00000001\r\nOK\r\n",
                             "+QCICCID: 000000000000000000x\r\nOK\r\n", "OK\r\n"}) {
        script = {{"AT+QCICCID", card}};
        assert(!modem.simFingerprint(fingerprint) && !digest_requests && script.empty());
    }
    script = {{"AT+QCICCID", "+QCICCID: 0000000000000000001\r\nOK\r\n"}};
    assert(modem.simFingerprint(fingerprint) && digest_requests == 1 && script.empty());
    for (unsigned i = 0; i < sizeof(fingerprint); ++i) assert(fingerprint[i] == 64+i);
    using Result = Nbiot::SelectionResult;
    assert(modem.selectOperator("0010x") == Result::ERROR);
    for (auto result : {std::make_pair("OK\r\n", Result::OK),
                        std::make_pair("+CME ERROR: 30\r\n", Result::ERROR),
                        std::make_pair("", Result::UNCERTAIN)}) {
        const uint32_t start = millis();
        script = {{"AT+COPS=1,2,\"001023\",9", result.first}};
        assert(modem.selectOperator("001023") == result.second && script.empty());
        if (result.second == Result::UNCERTAIN) assert(uint32_t(millis()-start) >= 120000);
    }
    script = {{"AT+COPS=0", "OK\r\n"}};
    assert(modem.selectOperator(nullptr) == Result::OK && script.empty());
}

void connected(NbiotService& svc, uint32_t at = 0) {
    now_ms = at;
    svc.cfg_.uart = &Serial;
    svc.modem_.uart_ = &Serial;
    assert(svc.refreshRegistration() == R::REGISTERED_HOME);
    svc.state_ = S::MQTT_CONNECT;
    assert(svc.step());
    assert(svc.ready());
    assert(svc.statusFlags() == 3);
}

uint32_t next_batch = 0;
bool applicationItem(void* out) {
    auto& item = *static_cast<NbiotService::PubItem*>(out);
    item.json = strdup(next_batch ? "{\"samples\":[1]}" : "{\"fragment\":1}");
    item.batch_id = next_batch;
    if (!next_batch) strcpy(item.topic, "fixture/catalog");
    take_item = nullptr;
    return true;
}


void sendReceipt(NbiotService& service, const char* digest, uint16_t mask) {
    char receipt[128];
    snprintf(receipt, sizeof(receipt),
             "{\"schema_version\":\"4.0\",\"digest\":\"%s\",\"stored_mask\":%u}", digest, mask);
    assert(service.receipt_topic_[0]);
    NbiotService::messageReceived(service.receipt_topic_, receipt, &service);
}

unsigned logCount(const char* event) {
    unsigned count = 0;
    for (size_t offset = 0; (offset = serial_logs.find(event, offset)) != std::string::npos; ++offset) ++count;
    return count;
}

void registrationLoggingPreservesFreshness() {
    NbiotService service;
    service.modem_.uart_ = &Serial;
    now_ms = UINT32_MAX-100;
    serial_logs.clear();
    registration_response = "+CEREG: 0,2\r\nOK\r\n";
    for (unsigned i = 0; i < 10; ++i) {
        assert(service.refreshRegistration() == R::SEARCHING && service.last_registration_check_ms_ == now_ms);
        now_ms += 5000;
    }
    assert(logCount("event=nbiot.network_status ") == 1);
    registration_response = "ERROR\r\n";
    assert(service.refreshRegistration() == R::UNKNOWN);
    for (unsigned i = 0; i < 24; ++i) {
        now_ms += 5000;
        assert(service.refreshRegistration() == R::UNKNOWN && service.last_registration_check_ms_ == now_ms);
    }
    assert(logCount("stage=network_registration ") == 2);
    assert(logCount("event=nbiot.network_status ") == 3);
    registration_response = "+CEREG: 0,1\r\nOK\r\n";
    assert(service.refreshRegistration() == R::REGISTERED_HOME);
    assert(logCount("event=nbiot.network_status ") == 4);
}

void rolloverPreservesActiveSession() {
    for (const auto failure : {RolloverFailure::VALIDATION, RolloverFailure::MATERIAL,
                              RolloverFailure::UPLOAD, RolloverFailure::START, RolloverFailure::CONNECT,
                              RolloverFailure::APPLICATION, RolloverFailure::IDENTITY, RolloverFailure::COMMIT}) {
        NbiotService service;
        connected(service);
        candidate_available = true;
        rollover_failure = failure;
        const auto old_promotions = promotions;
        const auto old_active = active_attempts;
        const auto old_candidates = candidate_attempts;
        const auto old_deferrals = deferrals;
        service.state_ = S::MQTT_START;
        for (int step = 0; step < 4 && !service.ready(); ++step) assert(service.step());
        assert(service.ready() && candidate_available && promotions == old_promotions);
        assert(active_attempts == old_active + 1 && candidate_attempts == old_candidates + 1);
        assert(!modem_candidate && deferrals == old_deferrals + (failure != RolloverFailure::VALIDATION));
        now_ms += NbiotService::kCandidateRetryMs - 1;
        assert(service.step() && service.ready());
        rollover_failure = RolloverFailure::NONE;
        now_ms += 1;
        assert(service.step() && !service.ready());
        assert(service.step() && !service.ready());
        assert(service.step() && service.ready() && promotions == old_promotions + 1 && !candidate_available);
    }

    NbiotService first_install;
    connected(first_install);
    active_available = false;
    candidate_available = true;
    rollover_failure = RolloverFailure::COMMIT;
    first_install.state_ = S::MQTT_START;
    assert(first_install.step() && !first_install.ready());
    assert(!first_install.step() && !first_install.ready() && candidate_available);
    candidate_available = false;
    active_available = true;
    rollover_failure = RolloverFailure::NONE;
}

void publicTrustProbesWithoutSubscriptionsAndAdoptsAfterOldConnectionFails() {
    using mqttidentity::TrustState;
    auto& trust = mqttidentity::trust;
    trust.request_id.assign(32, 'a');
    trust.device_uid = "010101010101";
    trust.deployment = "ffffffffffff";
    trust.old_ca = "old-ca";
    trust.next_ca = "new-ca";
    trust.next_root_fingerprint.assign(64, 'b');
    trust.expires_at = 1800003600;
    trust.probe_port = 9443;
    trust.state = TrustState::STAGED;
    canary_reachable = false;
    NbiotService failed_probe;
    failed_probe.cfg_.port = 8883;
    connected(failed_probe);
    failed_probe.state_ = S::MQTT_START;
    assert(failed_probe.step() && failed_probe.step() && !failed_probe.ready());
    assert(failed_probe.step() && failed_probe.step() && failed_probe.ready());
    assert(trust.state == TrustState::STAGED &&
           public_connects.back() == std::make_pair(uint16_t(8883), std::string("old-ca")));

    canary_reachable = true;
    for (const uint32_t concurrent_lora : {0U, initial_epoch + 42}) {
        node_epoch = 0;
        ntp_epoch = initial_epoch;
        lora_during_ntp = concurrent_lora;
        NbiotService cold_start;
        cold_start.cfg_.port = 8883;
        cold_start.cfg_.uart = &Serial;
        cold_start.modem_.uart_ = &Serial;
        assert(cold_start.refreshRegistration() == R::REGISTERED_HOME);
        cold_start.state_ = S::MQTT_START;
        const auto previous_connects = public_connects.size();
        assert(cold_start.step() && cold_start.step());
        assert(public_connects.size() == previous_connects + 1);
        assert(public_connects.back() == std::make_pair(uint16_t(9443), std::string("new-ca")));
        assert(trust.state == TrustState::PROBED);
        assert(node_epoch == (concurrent_lora ? concurrent_lora : initial_epoch) && modem_epoch == node_epoch);
        trust.state = TrustState::STAGED;
    }
    node_epoch = initial_epoch;
    ntp_epoch = lora_during_ntp = 0;
    NbiotService service;
    service.cfg_.port = 8883;
    modem_public_ca.clear();
    connected(service);
    service.state_ = S::MQTT_START;
    const auto subscriptions = application_subscriptions;
    assert(service.step() && service.step());
    assert(trust.state == TrustState::PROBED && application_subscriptions == subscriptions);
    assert(public_connects.back() == std::make_pair(uint16_t(9443), std::string("new-ca")));
    assert(service.step() && service.step() && service.ready());
    assert(trust.state == TrustState::PREPARED && application_subscriptions > subscriptions);
    assert(public_connects.back() == std::make_pair(uint16_t(8883), std::string("old-ca")));

    production_uses_new_ca = true;
    service.state_ = S::MQTT_START;
    assert(service.step() && service.step() && !service.ready());
    assert(trust.state == TrustState::PREPARED);
    assert(service.step() && service.step() && service.ready());
    assert(trust.state == TrustState::ACTIVATED);
    assert(public_connects.back() == std::make_pair(uint16_t(8883), std::string("new-ca")));

    production_uses_new_ca = false;
    NbiotService rebooted;
    rebooted.cfg_.port = 8883;
    modem_public_ca.clear();
    connected(rebooted);
    rebooted.state_ = S::MQTT_START;
    assert(rebooted.step() && rebooted.step() && !rebooted.ready());
    assert(rebooted.step() && rebooted.step() && rebooted.ready());
    assert(trust.state == TrustState::ACTIVATED);
    assert(public_connects.back() == std::make_pair(uint16_t(8883), std::string("old-ca")));
    trust.state = TrustState::STAGED;
    trust.retired_ca_file = "ml-ca-0123456789abcdef0123.pem";
    cleanup_succeeds = false;
    NbiotService queued_cleanup;
    queued_cleanup.cfg_.port = 8883;
    connected(queued_cleanup);
    queued_cleanup.state_ = S::MQTT_START;
    const auto initial_cleanup_attempts = cleanup_attempts;
    assert(queued_cleanup.step() && queued_cleanup.step() && queued_cleanup.ready());
    assert(cleanup_attempts == initial_cleanup_attempts + 1);
    assert(public_connects.back() == std::make_pair(uint16_t(8883), std::string("old-ca")));
    cleanup_succeeds = true;
    now_ms += NbiotService::kCandidateRetryMs;
    assert(queued_cleanup.step() && queued_cleanup.state_ == S::MQTT_START);
    assert(queued_cleanup.step() && queued_cleanup.step());
    assert(cleanup_attempts == initial_cleanup_attempts + 2 && trust.retired_ca_file.empty());
    assert(public_connects.back() == std::make_pair(uint16_t(9443), std::string("new-ca")));
    trust = {};
}

void catalogDoesNotBlockTelemetry() {
    NbiotService service;
    NbiotService::Config config{};
    config.uart = &Serial;
    assert(service.begin(config));
    registration_response = "+CEREG: 0,1\r\nOK\r\n";
    response = "+CMQTTDISC: 0,0\r\nOK\r\n";
    connected(service, UINT32_MAX - 250);
    const uint32_t queued_at = millis();
    sent_topics.clear();
    catalog_authority_online = false;

    const char* control_topics[] = {
        "modulinkr/v2/fixture/2/register/catalog/0",
        "modulinkr/v2/fixture/2/register/catalog/1",
        "modulinkr/v2/fixture/2/register/catalog/2",
        "modulinkr/v2/fixture/2/register/catalog/3",
    };
    constexpr uint32_t catalog_ttl_ms = 90000;
    uint32_t tracked_ticket = 0;
    assert(service.publishMessage(control_topics[0], "{}", &tracked_ticket, catalog_ttl_ms));
    for (unsigned i = 1; i < 4; ++i)
        assert(service.publishMessage(control_topics[i], "{}"));
    using MessageState = NbiotService::MessageState;
    assert(tracked_ticket && service.messageState(tracked_ticket) == MessageState::PENDING);
    for (unsigned i = 0; i < 4; ++i) {
        now_ms += 100;
        assert(service.step() && service.ready());
    }
    assert(pending_catalog_checks == 4 && sent_topics.empty());

    const std::string bad_digest(64, '0');
    for (uint32_t id = 70; id < 73; ++id) {
        assert(service.publish("{\"samples\":[1]}", id, 1));
        assert(!service.publish("{\"samples\":[2]}", id + 100, 1));
        assert(service.step() && service.ready());
        assert(service.lastPublishedBatchId() == id && service.batchPublishFinished(id));
        assert(sent_topics.size() == id - 69);
        assert(sent_topics.back() == service.cfg_.topic_batch);
        assert(service.storedBatchMask(id) == 0);
        sendReceipt(service, bad_digest.c_str(), 1);
        assert(service.storedBatchMask(id) == 0);
        sendReceipt(service, service.receipt_digest_, 1);
        assert(service.storedBatchMask(id) == 1);
        for (unsigned i = 0; i < 4; ++i) {
            now_ms += 5000;
            assert(service.step() && service.ready());
        }
    }
    assert(!catalog_authority_online && sent_topics.size() == 3);

    authorized_catalog = control_topics[1];
    for (unsigned attempt = 0; attempt < 4 && sent_topics.size() == 3; ++attempt)
        assert(service.step() && service.ready());
    assert(sent_topics.size() == 4 && sent_topics.back() == control_topics[1]);
    authorized_catalog = nullptr;
    uint32_t generic_ticket = 0;
    assert(service.publishMessage("fixture/health", "{}", &generic_ticket));
    for (unsigned attempt = 0; attempt < 4 && sent_topics.size() == 4; ++attempt)
        assert(service.step() && service.ready());
    assert(sent_topics.size() == 5 && sent_topics.back() == "fixture/health");
    assert(service.lastMessagePublished() == generic_ticket && generic_ticket > tracked_ticket);
    assert(service.messageState(tracked_ticket) == MessageState::PENDING);

    now_ms = queued_at + catalog_ttl_ms;
    for (unsigned i = 0; i < 4; ++i) assert(service.step() && service.ready());
    assert(service.messageState(tracked_ticket) == MessageState::FAILED);

    catalog_authority_online = true;
    for (unsigned i = 0; i < 4; ++i) assert(service.step() && service.ready());
    assert(sent_topics.size() == 7);
    for (const auto& topic : sent_topics) assert(topic != control_topics[0]);
    assert(service.messageState(tracked_ticket) == MessageState::FAILED);

    uint32_t confirmed_ticket = 0;
    assert(service.publishMessage(control_topics[0], "{}", &confirmed_ticket, catalog_ttl_ms));
    assert(service.messageState(confirmed_ticket) == MessageState::PENDING);
    assert(service.step() && service.ready());
    assert(service.messageState(confirmed_ticket) == MessageState::PUBLISHED);
    assert(service.messageState(tracked_ticket) == MessageState::FAILED);
    std::puts("OK: the VM confirms telemetry while the four catalog messages await authorization");
}

int main() {
    NbiotService background;
    NbiotService::Config config{};
    config.uart = &Serial;
    assert(background.begin(config) && modem_tasks == 1);
    assert(!recovery_checks && !search_timeouts && !confirmed_deliveries && last_command.empty());
    Nbiot modem;
    assert(modem.mqttConnectionState() == M::UNKNOWN);
    modem.uart_ = &Serial;
    queryOperator(modem);
    NbiotService signal_report;
    for (int raw = 0; raw <= 31; ++raw) {
        for (int ber : {0, 7, 99}) {
            signal_response = "AT+CSQ\r\n+CEREG: 2\r\n+CSQ: " + std::to_string(raw)
                + " , " + std::to_string(ber) + "\r\nOK\r\n";
            signal_report.csq_dbm_ = modem.getCSQ();
            assert(signal_report.csqDbm() == -113 + 2 * raw && signal_report.csqRaw() == raw);
        }
    }
    for (const char* unknown : {"+CSQ: 99,99\r\nOK\r\n", "+CSQ: ,99\r\nOK\r\n",
             "+CSQ: bad,99\r\nOK\r\n", "+CSQ: 4x,99\r\nOK\r\n", "+CSQ: +4,7\r\nOK\r\n",
             "+CSQ: -1,7\r\nOK\r\n", "+CSQ: 32,7\r\nOK\r\n", "+CSQ: 100,0\r\nOK\r\n",
             "+CSQ: 4,8\r\nOK\r\n", "+CSQ: 4,99x\r\nOK\r\n", "+CSQ: 4,\r\nOK\r\n",
             "+CSQ: 4,7,0\r\nOK\r\n", "+CSQ: 4,99\r\n", "+CSQ: 4,99\r\nERROR\r\n",
             "+CSQ: 4,99\r\n+CME ERROR: 3\r\n", "OK\r\n", "+CSQ: 0,0\r\n+CSQ: 1,0\r\nOK\r\n"}) {
        signal_response = unknown;
        signal_report.csq_dbm_ = modem.getCSQ();
        assert(signal_report.csqDbm() == INT8_MIN && signal_report.csqRaw() == 255);
    }
    signal_response = "+CSQ: 16,99\r\nOK\r\n";
    const char* ok = "\r\nOK\r\n";
    const char* full = "+CFUN: 1\r\nOK\r\n";
    const char* same = "AT+CGDCONT?\r\n+CGDCONT: 10,\"IP\",\"other\"\r\n"
                       "+CEREG: 2\r\n+CGDCONT: 1,\"IP\",\"test.APN\",\"\",0,0\r\nOK\r\n";
    for (auto disabled : {"+CFUN: 0\r\nOK\r\n", "+CFUN: 4\r\nOK\r\n"}) {
        script = {{"AT+CFUN?", disabled}, {"AT+CFUN=1", ok}, {"AT+CFUN?", full}};
        assert(modem.ensureFullFunctionality() && script.empty());
        script = {{"AT+CFUN?", disabled}, {"AT+CFUN=1", ""}, {"AT+CFUN?", full}};
        assert(modem.ensureFullFunctionality() && script.empty());
    }
    for (auto unreadable : {"+CFUN: 0\r\nOK\r\n", "+CFUN: 4\r\nOK\r\n", "+CFUN: 1\r\n", "OK\r\n", "ERROR\r\n"}) {
        script = {{"AT+CFUN?", "+CFUN: 0\r\nOK\r\n"}, {"AT+CFUN=1", ""}, {"AT+CFUN?", unreadable}};
        assert(!modem.ensureFullFunctionality() && script.empty());
    }
    script = {{"AT+CFUN?", "+CFUN: 0\r\nOK\r\n"}, {"AT+CFUN=1", "+CME ERROR: 3\r\n"}, {"AT+CFUN?", full}};
    assert(!modem.ensureFullFunctionality() && modem.lastResponse() == "+CME ERROR: 3" && script.empty());
    for (auto bad : {"+CFUN: 4\r\n", "+CFUN: 40\r\nOK\r\n", "OK\r\n",
                      "+CFUN: 1\r\nERROR\r\n", "+CFUN: 1\r\n+CFUN: 0\r\nOK\r\n"}) {
        script = {{"AT+CFUN?", bad}};
        assert(!modem.ensureFullFunctionality() && script.empty());
    }
    script = {{"AT+CPIN?", "+CPIN: SIM PIN\r\nOK\r\n"}};
    assert(!modem.isSimReady() && modem.lastResponse() == "SIM PIN" && script.empty());
    script = {{"AT+CGDCONT?", same}, {"AT+CEREG=1", ok}};
    assert(modem.configureAPN("test.apn", "unused", "unused") && script.empty());
    const char* set_apn = "AT+CGDCONT=1,\"IP\",\"test.apn\"";
    for (auto context : {"OK\r\n", "+CGDCONT: 10,\"IP\",\"test.apn\"\r\nOK\r\n",
                         "+CGDCONT: 1,\"IP\",\"test.apn.other\"\r\nOK\r\n",
                         "+CGDCONT: 1,\"IPV6\",\"test.apn\"\r\nOK\r\n"}) {
        script = {{"AT+CGDCONT?", context}, {"AT+CFUN=0", ok}, {set_apn, ok},
                  {"AT+CFUN=1", ok}, {"AT+CFUN?", full}, {"AT+CEREG=1", ok}};
        assert(modem.configureAPN("test.apn", "", "") && script.empty());
    }
    for (auto bad : {"+CGDCONT: 1,\"IP\",\"other\"\r\n", "+CGDCONT: 1,\"IP\r\nOK\r\n",
                      "+CGDCONT: bad\r\nOK\r\n", "+CGDCONT: 1,\"IP\",\"test.apn\"\r\nERROR\r\n"}) {
        script = {{"AT+CGDCONT?", bad}};
        assert(!modem.configureAPN("test.apn", "", "") && script.empty());
    }
    script = {{"AT+CGDCONT?", "OK\r\n"}, {"AT+CFUN=0", ""},
              {"AT+CFUN=1", ok}, {"AT+CFUN?", full}};
    assert(!modem.configureAPN("test.apn", "", "") && script.empty());
    script = {{"AT+CGDCONT?", "OK\r\n"}, {"AT+CFUN=0", ok},
              {set_apn, "+CME ERROR: 3\r\n"}, {"AT+CFUN=1", ok}, {"AT+CFUN?", full}};
    assert(!modem.configureAPN("test.apn", "", "") && modem.lastResponse() == "+CME ERROR: 3" && script.empty());
    for (auto restore : {std::make_pair("ERROR\r\n", full), std::make_pair(ok, "+CFUN: 0\r\nOK\r\n")}) {
        script = {{"AT+CGDCONT?", ok}, {"AT+CFUN=0", ok},
                  {set_apn, ok}, {"AT+CFUN=1", restore.first}, {"AT+CFUN?", restore.second}};
        assert(!modem.configureAPN("test.apn", "", "") && script.empty());
    }
    script = {{"AT+CGDCONT?", same}, {"AT+CEREG=1", "ERROR\r\n"}};
    assert(!modem.configureAPN("test.apn", "", "") && script.empty());
    response = "\r\n+CMQTTDISC: 0,0\r\nOK\r\n";
    assert(modem.mqttConnectionState() == M::CONNECTED);
    assert(last_command == "AT+CMQTTDISC?");
    response = "AT+CMQTTDISC?\r\n+CMQTTDISC: 0, 1\r\nOK\r\n";
    assert(modem.mqttConnectionState() == M::DISCONNECTED);
    for (auto invalid : {"", "OK\r\n", "ERROR\r\n", "+CMQTTDISC: 0,0\r\n",
             "+CMQTTDISC: 1,0\r\nOK\r\n", "+CMQTTDISC: 0,2\r\nOK\r\n",
             "+CMQTTDISC: 0,0junk\r\nOK\r\n", "+CMQTTDISC: 0,0\r\nERROR\r\n",
             "+CMQTTDISC: 0,0\r\n+CMQTTDISC: 0,1\r\nOK\r\n"}) {
        response = invalid;
        assert(modem.mqttConnectionState() == M::UNKNOWN);
    }

    assert(modem.getCEREG() == R::REGISTERED_HOME);
    assert(last_command == "AT+CEREG?");
    registration_response = "+CEREG: 2,5,\"ABCD\",\"1234\",9\r\nOK\r\n";
    assert(modem.getCEREG() == R::REGISTERED_ROAMING);
    registration_response = "+CEREG: 2\r\n+CEREG: 0,2\r\nOK\r\n";
    assert(modem.getCEREG() == R::SEARCHING);
    for (auto invalid : {"", "OK\r\n", "ERROR\r\n", "+CEREG: 0,1\r\n",
             "+CEREG: 0,1\r\nERROR\r\n", "+CEREG: 0,10\r\nOK\r\n",
             "+CEREG: 0,1junk\r\nOK\r\n", "+CEREG: 1\r\nOK\r\n",
             "+CEREG: 0,1\r\n+CEREG: 0,2\r\nOK\r\n"}) {
        registration_response = invalid;
        assert(modem.getCEREG() == R::UNKNOWN);
    }
    registration_response = "+CEREG: 0,1\r\nOK\r\n";

    NbiotService svc;
    assert(svc.begin(config));
    assert(!svc.ready()); assert(svc.statusFlags() == 12);
    connected(svc);
    queries = 0;
    serial_logs.clear();
    response = "+CMQTTDISC: 0,0\r\nOK\r\n";
    now_ms = 59999; assert(svc.step()); assert(queries == 0);
    now_ms = 60000; assert(svc.step()); assert(queries == 1);
    assert(svc.ready()); assert(publications == 0);
    now_ms = 119999; assert(svc.step()); assert(queries == 1);
    now_ms = 120000; assert(svc.step()); assert(queries == 2);
    assert(logCount("event=nbiot.mqtt_status ") == 1);

    response = "ERROR\r\n";
    now_ms = 180000; assert(svc.step());
    assert(!svc.ready()); assert(svc.statusFlags() == 5);
    assert(svc.state() == S::READY);
    response = "+CMQTTDISC: 0,0\r\nOK\r\n";
    now_ms = 240000; assert(svc.step());
    assert(svc.ready()); assert(svc.statusFlags() == 3);

    // Un checkpoint anterior debe esperar a que la SIM pueda responder.
    NbiotService startup;
    startup.state_ = S::SIM_CHECK;
    startup.modem_.uart_ = &Serial;
    startup.cfg_.apn = "test.apn";
    restoration_pending = true;
    script = {{"AT+CFUN?", "+CFUN: 4\r\nOK\r\n"}, {"AT+CFUN=1", ""}, {"AT+CFUN?", full},
              {"AT+CPIN?", "+CME ERROR: ue not power on\r\n"}};
    assert(!startup.step() && restoration_attempts == 0 && script.empty());
    script = {{"AT+CFUN?", full}, {"AT+CPIN?", "+CPIN: READY\r\nOK\r\n"},
              {"AT+CGDCONT?", same}, {"AT+CEREG=1", ok}};
    assert(startup.step() && startup.state() == S::APN_CONFIG && restoration_attempts == 0);
    assert(startup.step() && startup.state() == S::APN_CONFIG && restoration_attempts == 1);
    restoration_available = true;
    assert(startup.step() && startup.state() == S::REGISTERING && restoration_attempts == 2 && script.empty());

    response = "+CMQTTDISC: 0,1\r\nOK\r\n";
    now_ms = 300000; assert(svc.step());
    assert(!svc.ready()); assert(svc.statusFlags() == 1);
    assert(svc.state() == S::MQTT_START);
    unsigned previous = connections;
    assert(svc.step()); assert(resets == 1);
    connect_ok = false;
    assert(!svc.step()); assert(!svc.ready()); assert(svc.statusFlags() == 1);
    connect_ok = true;
    assert(svc.step()); assert(connections == previous + 2);
    assert(svc.ready()); assert(publications == 0);

    now_ms += 180001;
    assert(!svc.ready()); assert(svc.statusFlags() == 12);
    svc.refreshRegistration();
    assert(!svc.ready()); assert(svc.statusFlags() == 5);
    connected(svc, UINT32_MAX - 30000);
    previous = queries;
    response = "+CMQTTDISC: 0,0\r\nOK\r\n";
    now_ms += 59999; assert(svc.step()); assert(queries == previous);
    now_ms += 1; assert(svc.step()); assert(queries == previous + 1);
    assert(svc.ready());

    // Se reproduce la retirada del módem sin cambiar artificialmente READY.
    registration_response = "";
    response = "";
    now_ms += 60000;
    previous = queries;
    assert(!svc.step());
    assert(svc.state() == S::READY);
    assert(svc.statusFlags() == 12); assert(!svc.ready());
    assert(queries == previous); assert(publications == 0);
    svc.state_ = S::BACKOFF;
    assert(svc.statusFlags() == 12);

    // Al volver la alimentación se recorre la inicialización y se verifica CEREG.
    registration_response = "+CEREG: 0,1\r\nOK\r\n";
    response = "+CMQTTDISC: 0,0\r\nOK\r\n";
    svc.state_ = S::UART_INIT;
    svc.cfg_.apn = "test.apn";
    script = {{"AT+CFUN?", full}, {"AT+CPIN?", "+CPIN: READY\r\nOK\r\n"},
              {"AT+CGDCONT?", same}, {"AT+CEREG=1", ok}};
    for (unsigned i = 0; i < 6; ++i) assert(svc.step());
    assert(script.empty());
    assert(svc.ready()); assert(svc.statusFlags() == 3);

    // Un módem que responde pero busca red no está registrado.
    svc.cfg_.tls = true;
    registration_response = "+CEREG: 0,2\r\nOK\r\n";
    now_ms += 60000;
    assert(svc.step()); assert(svc.state() == S::REGISTERING);
    assert(svc.statusFlags() == 0); assert(!svc.ready());
    for (unsigned i = 0; i < 3; ++i) {
        now_ms += 30 * 60 * 1000;
        assert(svc.step() && svc.state() == S::REGISTERING && !svc.ready());
    }
    recovery_transport_requested = true;
    candidate_available = true;
    const auto previous_candidate_attempts = candidate_attempts;
    const auto previous_active_attempts = active_attempts;
    const auto previous_connections = connections;
    now_ms += 30 * 60 * 1000;
    assert(svc.step() && svc.state() == S::REGISTERING && !svc.ready());
    assert(recovery_transport_finishes == 1 && recovery_transport_connected);
    assert(connections == previous_connections + 1 && active_attempts == previous_active_attempts + 1);
    assert(candidate_attempts == previous_candidate_attempts && candidate_available);
    assert(publications == 0 && confirmed_deliveries == 0);
    recovery_transport_requested = false;
    candidate_available = false;
    registration_response = "+CEREG: 0,5\r\nOK\r\n";
    assert(svc.step()); assert(svc.state() == S::MQTT_START);
    assert(svc.statusFlags() == 1);
    assert(svc.step()); assert(svc.step());
    assert(svc.ready()); assert(svc.statusFlags() == 3);
    assert(publications == 0);
    assert(confirmed_deliveries == 0 && search_timeouts > 0);

    svc.cfg_.topic_batch = "fixture/batch";
    svc.cfg_.tls = false;
    svc.expected_mask_ = 3;
    strcpy(svc.receipt_digest_, std::string(64, 'a').c_str());
    next_batch = 41; svc.receipt_batch_id_=41; svc.batch_state_=NbiotService::BatchState::QUEUED; take_item = applicationItem;
    assert(svc.step() && svc.lastPublishedBatchId() == 41 && confirmed_deliveries == 0);
    sendReceipt(svc, svc.receipt_digest_, 1);
    assert(svc.step() && confirmed_deliveries == 0);
    svc.cfg_.tls = true;
    publish_ok = false;
    svc.stored_mask_ = 0;
    next_batch = 42; svc.receipt_batch_id_=42; svc.batch_state_=NbiotService::BatchState::QUEUED; take_item = applicationItem;
    assert(!svc.step() && svc.lastPublishedBatchId() == 41 && confirmed_deliveries == 0);
    publish_ok = true;
    svc.batch_state_=NbiotService::BatchState::QUEUED; take_item = applicationItem;
    assert(svc.step() && svc.lastPublishedBatchId() == 42 && confirmed_deliveries == 0);
    sendReceipt(svc, std::string(64, 'b').c_str(), 1);
    sendReceipt(svc, svc.receipt_digest_, 4);
    assert(svc.step() && confirmed_deliveries == 0 && !svc.storedBatchMask(42));
    sendReceipt(svc, svc.receipt_digest_, 1);
    assert(confirmed_deliveries == 0 && svc.storedBatchMask(42) == 1);
    assert(svc.step() && confirmed_deliveries == 1);
    sendReceipt(svc, svc.receipt_digest_, 2);
    assert(svc.step() && confirmed_deliveries == 1 && svc.storedBatchMask(42) == 3);
    next_batch = 0; take_item = applicationItem;
    assert(svc.step() && confirmed_deliveries == 1);
    catalogDoesNotBlockTelemetry();
    registrationLoggingPreservesFreshness();
    rolloverPreservesActiveSession();
    publicTrustProbesWithoutSubscriptionsAndAdoptsAfterOldConnectionFails();
    std::puts("OK: MQTT and CEREG parsers, timers, modem loss/recovery, registration, freshness, rollover; no probe publications");
}
'''


class MqttStatusTests(unittest.TestCase):
    def test_modem_query_and_service(self):
        compiler = shutil.which("clang++") or shutil.which("g++")
        self.assertIsNotNone(compiler, "Se requiere un compilador C++ de escritorio")
        driver = (SRC / "nbiot.cpp").read_text()
        start = driver.index("Nbiot::MqttState Nbiot::mqttConnectionState()")
        end = driver.index("bool Nbiot::mqttPublish(", start)
        registration_start = driver.index("Nbiot::CeregStatus Nbiot::getCEREG()")
        registration_end = driver.index("uint32_t Nbiot::readClock()", registration_start)
        setup = driver[driver.index("bool Nbiot::setupCommand("):registration_start]
        sim = driver[driver.index("bool Nbiot::isSimReady("):driver.index("String Nbiot::readIMSI()")]
        operator_query = driver[driver.rindex("namespace {", 0, driver.index("bool validOperatorCode(")):]
        with tempfile.TemporaryDirectory(prefix="modulinkr-mqtt-test-") as temp:
            root = Path(temp)
            (root / "Arduino.h").write_text(ARDUINO)
            (root / 'mbedtls').mkdir()
            (root / 'mbedtls/md.h').write_text('#pragma once\n#include <cstdint>\n#include <cstddef>\nconstexpr int MBEDTLS_MD_SHA256=1;\nconst int* mbedtls_md_info_from_type(int);\nint mbedtls_md(const int*,const uint8_t*,size_t,uint8_t*);\n')
            (root / 'mbedtls/platform_util.h').write_text('#include <cstring>\ninline void mbedtls_platform_zeroize(void* p, size_t n) { memset(p,0,n); }\n')
            (root / "esp_timer.h").write_text("#include <Arduino.h>\ninline int64_t esp_timer_get_time() { return int64_t(now_ms) * 1000; }\n")
            (root / "freertos").mkdir()
            for name in ("FreeRTOS.h", "task.h", "queue.h"):
                (root / "freertos" / name).write_text(FREERTOS if name == "FreeRTOS.h"
                                                      else '#include "FreeRTOS.h"\n')
            harness = root / "test.cpp"
            harness.write_text(IDENTITY_CPP+HARNESS.replace("// DRIVER_QUERY", driver[start:end]
                                              + driver[registration_start:registration_end] + setup + sim
                                              + operator_query))
            executable = root / "test-mqtt"
            subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-DNBIOT_SETUP_TEST", "-DNBIOT_CAPTURE_LOGS",
                            "-I", str(root), "-I", str(SRC), '-I', str(SRC.parent / '.pio/libdeps/atom-lite/ArduinoJson/src'), str(harness),
                            str(SRC / "nbiot_service.cpp"), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)



class RenewalStorageTests(unittest.TestCase):
    def test_renewal_checks_reuse_the_active_expiry(self):
        src = SRC
        identity = (src / "mqtt_identity.cpp").read_text()
        credentials = (src / "mqtt_credentials.cpp").read_text()
        def function(source, declaration):
            start = source.index(declaration)
            return source[start:source.index("\n}", start) + 2]

        preamble = identity.split("namespace {", 1)[1].split("struct Guard", 1)[0]
        fixture = r"""
#include <Arduino.h>
#include <ArduinoJson.h>
#include <cassert>
#include <cstring>
using SemaphoreHandle_t = void*;
""" + preamble.replace("PublicTrust public_trust;", "") + r"""
struct Guard {};
bool begin() { return true; }
struct Storage {
    unsigned probes = 0;
    bool pending = true;
    bool exists(const char* path) { ++probes; return std::strcmp(path, kPending) != 0 || pending; }
    bool remove(const char* path) { assert(std::strcmp(path, kPending) == 0); pending = false; return true; }
} LittleFS;
unsigned attempts = 0;
bool readDocument(const char* path, JsonDocument& document) {
    assert(std::strcmp(path, kActive) == 0);
    if (++attempts == 1) return false;
    document["not_after"] = 1800000000ULL;
    return true;
}
"""
        fixture += "\nnamespace mqttcredentials {\n" + function(credentials, "uint64_t renewalAt(") + "\n}\n"
        fixture += function(identity, "bool renewalDue(")
        fixture += r"""
int main() {
    const auto due = mqttcredentials::renewalAt(1800000000ULL);
    assert(!renewalDue(0) && LittleFS.probes == 0);
    for (int i = 0; i < 100; ++i) assert(!renewalDue(due));
    assert(attempts == 0 && LittleFS.probes == 1);
    candidate_invalid = true;
    renewal_state = RenewalState::UNREAD;
    assert(!renewalDue(due));
    assert(renewalDue(due));
    const unsigned initialized_probes = LittleFS.probes;
    for (int i = 0; i < 1000; ++i) assert(!renewalDue(due - 1));
    assert(renewalDue(due + 1) && !renewalDue(due - 1));
    assert(attempts == 2 && LittleFS.probes == initialized_probes && LittleFS.pending);
}
"""
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            (build / "Arduino.h").write_text(ARDUINO)
            (build / "renewal.cpp").write_text(fixture)
            binary = build / "renewal"
            subprocess.run(["c++", "-std=c++17", "-I", str(build), "-I",
                            str(src.parent / ".pio/libdeps/atom-lite/ArduinoJson/src"),
                            str(build / "renewal.cpp"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
