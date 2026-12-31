// La clave privada permanece en NVS; USB transporta únicamente CSR y certificados públicos.
#include "mqtt_identity.h"
#include "replacement_candidate.h"
#include "mqtt_credentials.h"
#include "mqtt_public_ca_file.h"
#include "device_identity.h"
#include <LittleFS.h>
#include <Preferences.h>
#include <bootloader_random.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>
#include <mbedtls/md.h>
#include <mbedtls/platform_util.h>
#include <cstring>

namespace mqttidentity {
namespace {
constexpr const char* kActive = "/mqtt-identity.json";
constexpr const char* kPending = "/mqtt-identity.next.json";
constexpr const char* kReplacement = "/mqtt-identity.replacement.json";
constexpr const char* kTemporary = "/mqtt-identity.tmp";
constexpr const char* kPublicTrust = "/mqtt-public-trust.json";
SemaphoreHandle_t mutex = nullptr;
bool connection_verified = false, candidate_failed = false, candidate_invalid = false;
enum class RenewalState { UNREAD, PENDING, ACTIVE };
RenewalState renewal_state = RenewalState::UNREAD;
uint64_t renewal_at = 0;
PublicTrust public_trust;
bool public_trust_loaded = false;
struct Guard {
    Guard() { xSemaphoreTake(mutex, portMAX_DELAY); }
    ~Guard() { xSemaphoreGive(mutex); }
};
std::string ownUid() {
    char uid[13]; deviceid::text(deviceid::own().uid, 6, uid); return uid;
}
int randomBytes(void*, unsigned char* data, size_t length) {
    esp_fill_random(data, length);
    if (esp_task_wdt_status(nullptr) == ESP_OK) esp_task_wdt_reset();
    delay(1); return 0;
}
bool readDocument(const char* path, JsonDocument& document) {
    File file = LittleFS.open(path, "r");
    return file && file.size() <= 24576 && !deserializeJson(document, file);
}
bool acceptsIssuerRoot(const JsonDocument& active, const JsonDocument& candidate, const char* deployment, uint64_t now) {
    const std::string old_root = active["issuer_root"] | "", new_root = candidate["issuer_root"] | "";
    if (std::strcmp(active["deployment_id"] | "", deployment)) return false;
    if (old_root == new_root) return true;
    const auto proof = candidate["issuer_root_transition"].as<JsonObjectConst>();
    if (proof.size() != 5 || !proof["valid_until"].is<uint64_t>()) return false;
    const mqttcredentials::RootTransition transition{
        proof["deployment_id"] | "", proof["previous_root"] | "", proof["next_root"] | "",
        proof["signature"] | "", proof["valid_until"].as<uint64_t>()
    };
    return mqttcredentials::verifyRootTransition(old_root, new_root, active["certificate"] | "",
                                                 deployment, transition, now);
}
std::string documentToken(JsonDocument& document) {
    const bool uploaded = document["uploaded"] | false;
    document.remove("uploaded");
    std::string content;
    if (!serializeJson(document, content)) return {};
    document["uploaded"] = uploaded;
    const auto* sha = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    unsigned char digest[32];
    if (!sha || mbedtls_md(sha, reinterpret_cast<const unsigned char*>(content.data()), content.size(), digest)) return {};
    return {reinterpret_cast<const char*>(digest), sizeof(digest)};
}
bool matchDocument(const Attempt& attempt, JsonDocument& document) {
    return !attempt.token.empty() && readDocument(attempt.pending ? kPending : kActive, document) &&
           documentToken(document) == attempt.token;
}
bool writeDocument(const char* path, JsonDocument& document) {
    const size_t expected = measureJson(document);
    if (!expected || expected > 24576) return false;
    File file = LittleFS.open(kTemporary, "w");
    if (!file) return false;
    const size_t written = serializeJson(document, file);
    file.flush(); file.close();
    if (written != expected) { LittleFS.remove(kTemporary); return false; }
    renewal_state = RenewalState::UNREAD;
    if (LittleFS.rename(kTemporary, path)) return true;
    LittleFS.remove(kTemporary);
    return false;
}
bool isHex(const std::string& value, size_t length) {
    return value.size() == length && value.find_first_not_of("0123456789abcdef") == std::string::npos;
}
bool savePublicTrust(const PublicTrust& plan) {
    JsonDocument document;
    document["request_id"] = plan.request_id;
    document["device_uid"] = plan.device_uid;
    document["deployment_id"] = plan.deployment;
    document["candidate_fingerprint"] = plan.candidate_fingerprint;
    document["next_root_fingerprint"] = plan.next_root_fingerprint;
    document["expires_at"] = plan.expires_at;
    document["probe_port"] = plan.probe_port;
    document["old_ca"] = plan.old_ca;
    document["next_ca"] = plan.next_ca;
    document["client_fingerprint"] = plan.client_fingerprint;
    document["state"] = static_cast<unsigned>(plan.state);
    if (!plan.retired_ca_file.empty()) document["retired_ca_file"] = plan.retired_ca_file;
    if (!writeDocument(kPublicTrust, document)) return false;
    public_trust = plan;
    public_trust_loaded = true;
    return true;
}
void loadPublicTrust() {
    if (public_trust_loaded) return;
    JsonDocument document;
    PublicTrust candidate;
    if (readDocument(kPublicTrust, document) && readPublicTrust(document.as<JsonObjectConst>(), candidate) &&
        !candidate.old_ca.empty() && !candidate.next_ca.empty()) {
        const unsigned state = document["state"] | 0U;
        candidate.client_fingerprint = document["client_fingerprint"] | "";
        if (state == static_cast<unsigned>(TrustState::STAGED) ||
                (state > static_cast<unsigned>(TrustState::STAGED) && state <= static_cast<unsigned>(TrustState::ACTIVATED) &&
                 isHex(candidate.client_fingerprint, 64))) {
            candidate.state = static_cast<TrustState>(state);
            const std::string retired = document["retired_ca_file"] | "";
            if (mqttcredentials::isPublicCaFile(retired) &&
                retired != mqttcredentials::publicCaFile(candidate.old_ca.c_str()) &&
                retired != mqttcredentials::publicCaFile(candidate.next_ca.c_str())) {
                candidate.retired_ca_file = retired;
            }
            public_trust = std::move(candidate);
        }
    }
    public_trust_loaded = true;
}
bool clearConsumedRequestIds(const JsonDocument& document) {
    const char* identifier = document["request_id"] | "";
    if (!*identifier) return true;
    Preferences preferences;
    if (!preferences.begin("ml-mqtt", false)) return false;
    bool cleared = true;
    for (const char* key : {"request_id", "usb_request"}) {
        if (preferences.getString(key, "") == identifier && !preferences.remove(key)) cleared = false;
    }
    preferences.end();
    return cleared;
}
bool readPrivate(std::string& value, bool* present = nullptr) {
    Preferences preferences;
    if (present) *present = true;
    if (!preferences.begin("ml-mqtt", true)) return false;
    if (present) *present = preferences.isKey("private_key");
    const size_t length = preferences.getBytesLength("private_key");
    if (length <= 12 || length > 2060) { preferences.end(); return false; }
    std::string record(length, '\0');
    const bool ok = preferences.getBytes("private_key", &record[0], length) == length && record.compare(0, 12, ownUid()) == 0;
    if (ok) value.assign(record.data() + 12, length - 12);
    mbedtls_platform_zeroize(&record[0], record.size());
    preferences.end(); return ok;
}
}

bool begin() {
    if (!mutex) {
        Preferences preferences;
        if (!preferences.begin("ml-mqtt", false)) return false;
        preferences.end();
        mutex = xSemaphoreCreateMutex();
    }
    return mutex != nullptr;
}

namespace {

int replacementEntropy(void*, unsigned char* data, size_t length) {
    if (esp_task_wdt_status(nullptr) == ESP_OK) esp_task_wdt_reset();
    delay(1);
    return replacement::replacementRandom(data, length) ? 0 : -1;
}

bool requestWithKey(std::string& csr, mqttcredentials::Random random) {
    std::string key;
    bool present = false;
    const bool existed = readPrivate(key, &present);
    if (!existed && present) return false;
    const bool generated = mqttcredentials::makeRequest(key, ownUid(), random, nullptr, csr);
    bool saved = generated;
    if (generated && !existed) {
        Preferences preferences;
        std::string record = ownUid() + key;
        saved = preferences.begin("ml-mqtt", false) && preferences.putBytes("private_key", record.data(), record.size()) == record.size();
        mbedtls_platform_zeroize(&record[0], record.size());
        preferences.end();
    }
    if (!key.empty()) mbedtls_platform_zeroize(&key[0], key.size());
    return generated && saved;
}

}  // namespace

bool request(std::string& csr) {
    if (!begin() || !deviceid::ready()) return false;
    Guard guard;
    JsonDocument active;
    // Si el Atom reinició al promover, el activo permite recuperar la limpieza de NVS.
    if (readDocument(kActive, active) && !clearConsumedRequestIds(active)) return false;
    bootloader_random_enable();
    const bool success = requestWithKey(csr, randomBytes);
    bootloader_random_disable();
    return success;
}

bool replacementRequest(std::string& csr) {
    if (!begin() || !deviceid::ready()) return false;
    Guard guard;
    return requestWithKey(csr, replacementEntropy);
}

bool replacementKey(std::string& private_key) {
    if (!begin() || !deviceid::ready()) return false;
    Guard guard;
    return readPrivate(private_key);
}

namespace {

bool sameReplacement(const JsonDocument& document, const configstore::ReplacementReceipt& receipt) {
    return document["replacement_operation"] == receipt.operation_id && document["replacement_hash"] == receipt.config_hash
        && document["replacement_origin"].is<uint8_t>() && document["replacement_origin"].as<uint8_t>() == receipt.origin
        && document["device_uid"] == ownUid();
}

bool stageReplacementRelease(JsonDocument& candidate, const std::string& commit_hash, bool renewing) {
    const std::string existing = candidate["replacement_commit"] | "";
    if (!existing.empty() && existing != commit_hash && !renewing) return false;
    if (existing != commit_hash) {
        candidate["replacement_commit"] = commit_hash;
        if (!writeDocument(kReplacement, candidate)) return false;
    }
    candidate.remove("replacement_operation");
    candidate.remove("replacement_hash");
    candidate.remove("replacement_origin");
    candidate.remove("replacement_prepare");
    candidate.remove("replacement_commit");
    candidate["slot"] = 0U;
    candidate["initial"] = true;
    candidate["state"] = "installed";
    candidate["uploaded"] = false;
    // La retención del JSON bloquea MQTT hasta dejar publicable el perfil exacto.
    if (!writeDocument(kPending, candidate)) return false;
    if (LittleFS.exists(kActive) && !LittleFS.remove(kActive)) return false;
    return !LittleFS.exists(kActive);
}

}  // namespace

bool stageReplacement(const configstore::ReplacementReceipt& receipt, const std::string& prepare_hash,
                      const ReplacementCredentials& credentials, uint32_t now) {
    if (!begin() || !now || !isHex(prepare_hash, 64) || !isHex(credentials.fingerprint, 64) ||
            !isHex(credentials.request_id, 32) || !isHex(credentials.deployment_id, 12) ||
            !credentials.port || credentials.broker.empty() || credentials.broker.size() > 48 ||
            configstore::replacementState() != configstore::ReplacementState::Held) return false;
    Guard guard;
    JsonDocument existing;
    if (LittleFS.exists(kReplacement)) {
        if (!readDocument(kReplacement, existing)) return false;
        // El marcador de un relevo anterior no puede sustituirse mientras se aplica ese mismo perfil.
        if (sameReplacement(existing, receipt) && existing["replacement_commit"].is<const char*>()) {
            return existing["replacement_prepare"] == prepare_hash && existing["fingerprint"] == credentials.fingerprint;
        }
    }
    std::string key;
    mqttcredentials::CertificateInfo certificate;
    if (!readPrivate(key)) return false;
    const auto uid = ownUid();
    const bool valid = mqttcredentials::verify(credentials.certificate, credentials.issuer_root,
        credentials.server_ca, uid, key, now, certificate) && credentials.fingerprint == certificate.fingerprint;
    mbedtls_platform_zeroize(&key[0], key.size());
    if (!valid) return false;
    JsonDocument document;
    document["device_uid"] = uid;
    document["request_id"] = credentials.request_id;
    document["deployment_id"] = credentials.deployment_id;
    document["purpose"] = "supernode_mqtt";
    document["certificate"] = credentials.certificate;
    document["issuer_root"] = credentials.issuer_root;
    document["fingerprint"] = certificate.fingerprint;
    document["not_after"] = certificate.not_after;
    document["broker"]["host"] = credentials.broker;
    document["broker"]["port"] = credentials.port;
    document["broker"]["server_ca"] = credentials.server_ca;
    document["replacement_operation"] = receipt.operation_id;
    document["replacement_hash"] = receipt.config_hash;
    document["replacement_origin"] = receipt.origin;
    document["replacement_prepare"] = prepare_hash;
    return writeDocument(kReplacement, document);
}

bool prepareReplacementRelease(const configstore::ReplacementReceipt& receipt, const std::string& prepare_hash,
                               const std::string& commit_hash) {
    if (!begin() || !isHex(prepare_hash, 64) || !isHex(commit_hash, 64) ||
            configstore::replacementState() != configstore::ReplacementState::Held) return false;
    Guard guard;
    JsonDocument candidate;
    if (!readDocument(kReplacement, candidate) || !sameReplacement(candidate, receipt) ||
            candidate["replacement_prepare"] != prepare_hash) return false;
    return stageReplacementRelease(candidate, commit_hash, false);
}

bool replacementResumeIdentity(const configstore::ReplacementReceipt& receipt, const std::string& request_id,
                               const std::string& deployment, const std::string& fingerprint) {
    if (!begin() || !isHex(fingerprint, 64) || configstore::replacementState() != configstore::ReplacementState::Held)
        return false;
    Guard guard;
    JsonDocument document;
    return readDocument(kReplacement, document) && sameReplacement(document, receipt) &&
        document["request_id"] == request_id && document["deployment_id"] == deployment &&
        document["fingerprint"] == fingerprint && isHex(document["replacement_prepare"] | "", 64);
}

bool prepareReplacementResume(const configstore::ReplacementReceipt& receipt, const std::string& fingerprint,
                              const std::string& commit_hash) {
    if (!begin() || !isHex(fingerprint, 64) || !isHex(commit_hash, 64) ||
            configstore::replacementState() != configstore::ReplacementState::Held) return false;
    Guard guard;
    JsonDocument candidate;
    if (!readDocument(kReplacement, candidate) || !sameReplacement(candidate, receipt) ||
            candidate["fingerprint"] != fingerprint || !isHex(candidate["replacement_prepare"] | "", 64)) return false;
    return stageReplacementRelease(candidate, commit_hash, true);
}

bool replacementReleaseMatches(const configstore::ReplacementReceipt& receipt, const std::string& commit_hash) {
    if (!begin() || !isHex(commit_hash, 64)) return false;
    Guard guard;
    JsonDocument document;
    return readDocument(kReplacement, document) && sameReplacement(document, receipt) &&
        document["replacement_commit"] == commit_hash;
}

bool stage(const char* content, size_t length, bool usb, const std::string& manual_request,
           const std::string& expected_fingerprint) {
    if (!begin() || !content || !length || length > 24576) return false;
    Guard guard;
    JsonDocument document, previous;
    if (deserializeJson(document, content, length) || std::string(document["device_uid"] | "") != ownUid() ||
        std::strcmp(document["purpose"] | "", "supernode_mqtt") != 0) return false;
    const char* deployment = document["deployment_id"] | "";
    const char* broker = document["broker"]["host"] | "";
    if (std::strlen(deployment) != 12 || std::strlen(broker) == 0 || std::strlen(broker) > 48 ||
        !document["broker"]["port"].is<uint16_t>() || !document["broker"]["port"].as<uint16_t>()) return false;
    const bool active = readDocument(kActive, previous);
    if ((!active && LittleFS.exists(kActive)) ||
        (active && (!previous["slot"].is<unsigned>() || previous["slot"].as<unsigned>() > 1))) return false;
    if (active && !acceptsIssuerRoot(previous, document, deployment, document["server_time"] | uint64_t(0))) return false;
    if (usb && std::strcmp(document["request_id"] | "", usbRequestId().c_str())) return false;
    if (!usb && (!active || std::strcmp(document["request_id"] | "",
            manual_request.empty() ? requestId().c_str() : manual_request.c_str()))) return false;
    if (!manual_request.empty() && (usb || expected_fingerprint != (previous["fingerprint"] | "") ||
            (!candidate_invalid && LittleFS.exists(kPending)))) return false;
    std::string key;
    mqttcredentials::CertificateInfo info;
    if (!readPrivate(key)) return false;
    const bool valid = mqttcredentials::verify(document["certificate"] | "", document["issuer_root"] | "",
        document["broker"]["server_ca"] | "", ownUid(), key, document["server_time"] | uint64_t(0), info);
    mbedtls_platform_zeroize(&key[0], key.size());
    if (!valid || (active && info.not_after <= previous["not_after"].as<uint64_t>())) return false;
    document["not_after"] = info.not_after;
    document["fingerprint"] = info.fingerprint;
    document["slot"] = active ? 1 - (previous["slot"] | 0U) : 0U;
    document["initial"] = usb && !active;
    document["state"] = "installed";
    document["uploaded"] = false;
    if (!writeDocument(kPending, document)) return false;
    candidate_failed = candidate_invalid = false;
    return true;
}

LoadResult load(const char* deployment, const char* broker, uint16_t port, uint32_t now,
                bool pending, Bundle& bundle, std::string& private_key, const std::string& trust_override) {
    if (!begin() || !deployment || !broker || !now) return LoadResult::INVALID;
    Guard guard;
    JsonDocument document;
    const char* path = pending ? kPending : kActive;
    const auto invalid = [&] {
        if (pending) {
            candidate_failed = candidate_invalid = true;
            renewal_state = RenewalState::UNREAD;
        }
        return LoadResult::INVALID;
    };
    if (!readDocument(path, document)) return LittleFS.exists(path) ? invalid() : LoadResult::MISSING;
    const auto uid = ownUid();
    if (document["device_uid"] != uid || document["purpose"] != "supernode_mqtt" ||
        std::strcmp(document["deployment_id"] | "", deployment) || std::strcmp(document["broker"]["host"] | "", broker) ||
        !document["broker"]["port"].is<uint16_t>() || document["broker"]["port"].as<uint16_t>() != port ||
        !document["slot"].is<unsigned>() || document["slot"].as<unsigned>() > 1) return invalid();
    const bool has_active = LittleFS.exists(kActive);
    const bool initial = pending && !has_active && (document["initial"] | false);
    if (initial && document["slot"].as<unsigned>() != 0) return invalid();
    if (pending && has_active) {
        JsonDocument active;
        if (!readDocument(kActive, active) || !active["slot"].is<unsigned>() || active["slot"].as<unsigned>() > 1 ||
            active["slot"].as<unsigned>() == document["slot"].as<unsigned>() ||
            !acceptsIssuerRoot(active, document, deployment, now)) return invalid();
    }
    std::string key;
    if (!readPrivate(key)) return invalid();
    mqttcredentials::CertificateInfo info;
    const std::string installed_ca = document["broker"]["server_ca"] | "";
    const bool valid = mqttcredentials::verify(document["certificate"] | "", document["issuer_root"] | "",
        trust_override.empty() ? installed_ca : trust_override, uid, key, now, info) && document["fingerprint"] == info.fingerprint &&
        document["not_after"].is<uint64_t>() && document["not_after"].as<uint64_t>() == info.not_after;
    if (valid) private_key = mqttcredentials::privatePem(key);
    mbedtls_platform_zeroize(&key[0], key.size());
    if (!valid || private_key.empty()) return invalid();
    bundle.certificate = document["certificate"].as<std::string>();
    bundle.server_ca = installed_ca;
    bundle.fingerprint = info.fingerprint;
    bundle.slot = document["slot"].as<unsigned>();
    bundle.initial = initial;
    bundle.uploaded = document["uploaded"] | false;
    bundle.attempt.pending = pending;
    bundle.attempt.token = documentToken(document);
    if (bundle.attempt.token.empty()) {
        mbedtls_platform_zeroize(&private_key[0], private_key.size());
        private_key.clear();
        return invalid();
    }
    return LoadResult::READY;
}

bool connected(const Attempt& attempt) {
    if (!begin()) return false;
    Guard guard;
    JsonDocument document;
    connection_verified = false;
    if (!matchDocument(attempt, document)) return false;
    if (attempt.pending) {
        renewal_state = RenewalState::UNREAD;
        if (!(document["uploaded"] | false) || !LittleFS.rename(kPending, kActive)) return false;
        candidate_failed = candidate_invalid = false;
        clearConsumedRequestIds(document);
    }
    connection_verified = true;
    return true;
}

void deferPending(const Attempt& attempt) {
    if (!attempt.pending || !begin()) return;
    Guard guard;
    JsonDocument document;
    if (matchDocument(attempt, document)) candidate_failed = true;
}

bool uploaded(const Attempt& attempt) {
    if (!attempt.pending || !begin()) return false;
    Guard guard;
    JsonDocument document;
    if (!matchDocument(attempt, document)) return false;
    if (document["uploaded"] | false) return true;
    document["uploaded"] = true;
    return writeDocument(kPending, document);
}

void status(JsonObject output) {
    if (!begin()) { output["state"] = "unavailable"; return; }
    if (xSemaphoreTake(mutex, 0) != pdTRUE) { output["state"] = "generating"; return; }
    JsonDocument document;
    bool pending = !candidate_failed && readDocument(kPending, document);
    if (!pending && !readDocument(kActive, document)) {
        pending = readDocument(kPending, document);
        if (!pending) { output["state"] = "missing"; xSemaphoreGive(mutex); return; }
    }
    output["state"] = candidate_failed ? "renewal_failed" : pending ? "installed" : connection_verified ? "connected" : "installed";
    output["fingerprint"] = document["fingerprint"];
    output["expires_at"] = document["not_after"];
    output["device_uid"] = ownUid();
    output["deployment_id"] = document["deployment_id"];
    output["broker_host"] = document["broker"]["host"];
    output["broker_port"] = document["broker"]["port"];
    xSemaphoreGive(mutex);
}

bool renewalDue(uint32_t now) {
    if (!begin() || !now) return false;
    Guard guard;
    // El servicio consulta el plazo en cada vuelta. Solo un cambio de identidad
    // requiere volver a leer el certificado de la flash compartida con el otro núcleo.
    if (renewal_state == RenewalState::UNREAD) {
        if (!candidate_invalid && LittleFS.exists(kPending)) {
            renewal_state = RenewalState::PENDING;
        } else {
            JsonDocument document;
            if (!readDocument(kActive, document)) return false;
            renewal_at = mqttcredentials::renewalAt(document["not_after"].as<uint64_t>());
            renewal_state = RenewalState::ACTIVE;
        }
    }
    return renewal_state == RenewalState::ACTIVE && uint64_t(now) >= renewal_at;
}

bool renewalStatus(const std::string& uid, std::string& fingerprint, bool& can_renew) {
    if (!begin() || (!uid.empty() && uid != ownUid())) return false;
    Guard guard;
    JsonDocument document;
    if (!connection_verified || !readDocument(kActive, document)) return false;
    fingerprint = document["fingerprint"] | "";
    can_renew = candidate_invalid || !LittleFS.exists(kPending);
    return fingerprint.size() == 64;
}

bool readPublicTrust(JsonObjectConst data, PublicTrust& plan) {
    plan.request_id = data["request_id"] | "";
    plan.device_uid = data["device_uid"] | "";
    plan.deployment = data["deployment_id"] | "";
    plan.candidate_fingerprint = data["candidate_fingerprint"] | "";
    plan.next_root_fingerprint = data["next_root_fingerprint"] | "";
    plan.old_ca = data["old_ca"] | "";
    plan.next_ca = data["next_ca"] | "";
    plan.expires_at = data["expires_at"] | uint32_t(0);
    plan.probe_port = data["probe_port"] | uint16_t(0);
    return isHex(plan.request_id, 32) && isHex(plan.device_uid, 12) && isHex(plan.deployment, 12) &&
        isHex(plan.candidate_fingerprint, 64) && isHex(plan.next_root_fingerprint, 64) &&
        plan.expires_at && plan.probe_port;
}

PublicTrust publicTrust() {
    if (!begin()) return {};
    Guard guard;
    loadPublicTrust();
    return public_trust;
}

bool publicTrustInProgress(uint32_t now) {
    if (!begin() || !now) return false;
    Guard guard;
    loadPublicTrust();
    return public_trust.state != TrustState::NONE && public_trust.state != TrustState::ACTIVATED &&
           public_trust.expires_at > now;
}

bool stagePublicTrust(const PublicTrust& plan, const std::string& connected_ca, uint32_t now) {
    if (!begin() || !now || plan.expires_at <= now || plan.device_uid != ownUid()) return false;
    Guard guard;
    if (!connection_verified || (!candidate_invalid && LittleFS.exists(kPending))) return false;
    JsonDocument active;
    if (!readDocument(kActive, active) || active["deployment_id"] != plan.deployment ||
        active["broker"]["port"] == plan.probe_port) return false;
    const auto previous = mqttcredentials::serverRootFingerprint(connected_ca, now);
    if (previous.empty() || previous == plan.next_root_fingerprint ||
        mqttcredentials::selectServerRoot(plan.old_ca, previous, now).empty()) return false;
    auto next_root = mqttcredentials::selectServerRoot(plan.next_ca, plan.next_root_fingerprint, now);
    if (next_root.empty()) return false;
    loadPublicTrust();
    if (public_trust.state != TrustState::NONE) {
        if (plan.request_id == public_trust.request_id ||
            (public_trust.expires_at > now && public_trust.state != TrustState::ACTIVATED)) return false;
    }
    auto staged = plan;
    staged.old_ca = connected_ca;
    staged.next_ca = std::move(next_root);
    staged.state = TrustState::STAGED;
    staged.retired_ca_file.clear();
    if (public_trust.deployment == staged.deployment && public_trust.device_uid == staged.device_uid) {
        const auto active_file = mqttcredentials::publicCaFile(staged.old_ca.c_str());
        const auto candidate_file = mqttcredentials::publicCaFile(staged.next_ca.c_str());
        if (active_file.empty() || candidate_file.empty()) return false;
        for (const auto& previous_file : {public_trust.retired_ca_file,
                mqttcredentials::publicCaFile(public_trust.old_ca.c_str()),
                mqttcredentials::publicCaFile(public_trust.next_ca.c_str())}) {
            if (previous_file.empty() || previous_file == active_file || previous_file == candidate_file ||
                previous_file == staged.retired_ca_file) continue;
            if (!staged.retired_ca_file.empty()) return false;
            staged.retired_ca_file = previous_file;
        }
    }
    return savePublicTrust(staged);
}

bool recordPublicTrust(const std::string& request_id, TrustState state, const std::string& client_fingerprint) {
    if (!begin() || !isHex(client_fingerprint, 64)) return false;
    Guard guard;
    loadPublicTrust();
    if (request_id != public_trust.request_id ||
        static_cast<unsigned>(state) != static_cast<unsigned>(public_trust.state) + 1 ||
        (state == TrustState::PREPARED && client_fingerprint != public_trust.client_fingerprint)) return false;
    auto next = public_trust;
    next.state = state;
    next.client_fingerprint = client_fingerprint;
    return savePublicTrust(next);
}

bool acknowledgeRetiredPublicCa(const std::string& request_id, const std::string& filename) {
    if (!begin() || !mqttcredentials::isPublicCaFile(filename)) return false;
    Guard guard;
    loadPublicTrust();
    if (request_id != public_trust.request_id || filename != public_trust.retired_ca_file) return false;
    auto updated = public_trust;
    updated.retired_ca_file.clear();
    return savePublicTrust(updated);
}

static std::string storedRequestId(const char* key) {
    Preferences preferences;
    if (!preferences.begin("ml-mqtt", false)) return {};
    String value = preferences.getString(key, "");
    if (value.length() != 32) {
        unsigned char bytes[16];
        bootloader_random_enable(); esp_fill_random(bytes, sizeof(bytes)); bootloader_random_disable();
        constexpr char hex[] = "0123456789abcdef";
        value = "";
        for (auto byte : bytes) { value += hex[byte >> 4]; value += hex[byte & 15]; }
        if (preferences.putString(key, value) != value.length()) value = "";
    }
    preferences.end(); return value.c_str();
}
std::string requestId() { return storedRequestId("request_id"); }
std::string usbRequestId() { return storedRequestId("usb_request"); }

bool reset() {
    if (!begin()) return false;
    Guard guard;
    Preferences preferences;
    if (!preferences.begin("ml-mqtt", false)) return false;
    const bool cleared = preferences.clear(); preferences.end();
    if (!cleared) return false;
    renewal_state = RenewalState::UNREAD;
    public_trust = {};
    public_trust_loaded = true;
    if (LittleFS.exists(kPublicTrust) && !LittleFS.remove(kPublicTrust)) return false;
    LittleFS.remove(kPending); LittleFS.remove(kActive);
    if (LittleFS.exists(kReplacement) && !LittleFS.remove(kReplacement)) return false;
    connection_verified = false; candidate_failed = candidate_invalid = false;
    return !LittleFS.exists(kPending) && !LittleFS.exists(kActive);
}
}
