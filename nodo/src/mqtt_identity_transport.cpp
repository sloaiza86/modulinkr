// Los fragmentos públicos se verifican completos antes de sustituir la credencial.
#include "mqtt_identity_transport.h"
#include "mqtt_identity.h"
#include "mqtt_credentials.h"
#include <ArduinoJson.h>
#include <esp_system.h>
#include <mbedtls/base64.h>
#include <mbedtls/md.h>
#include <algorithm>
#include <cstdlib>
#include <cstring>

namespace {
std::string nonce() {
    unsigned char bytes[16]; esp_fill_random(bytes, sizeof(bytes));
    constexpr char hex[] = "0123456789abcdef";
    std::string value;
    for (auto byte : bytes) { value += hex[byte >> 4]; value += hex[byte & 15]; }
    return value;
}
std::string sha256(const std::string& value) {
    unsigned char digest[32];
    const auto* algorithm = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!algorithm || mbedtls_md(algorithm, reinterpret_cast<const unsigned char*>(value.data()), value.size(), digest)) return {};
    constexpr char hex[] = "0123456789abcdef";
    std::string result;
    for (auto byte : digest) { result += hex[byte >> 4]; result += hex[byte & 15]; }
    return result;
}
bool publish(Nbiot& modem, const std::string& topic, JsonDocument& document) {
    std::string payload; serializeJson(document, payload);
    return payload.size() <= Nbiot::kMaxPublishPayloadBytes && modem.mqttPublish(topic.c_str(), payload.c_str(), 1);
}
bool isHex(const std::string& value, size_t length) {
    return value.size() == length && value.find_first_not_of("0123456789abcdef") == std::string::npos;
}
}

bool MqttIdentityTransport::connected(Nbiot& modem, const char* deployment, uint8_t publisher, const std::string& server_ca) {
    publisher_ = publisher;
    deployment_ = deployment;
    server_ca_ = server_ca;
    base_ = std::string("modulinkr/v2/") + deployment + "/" + std::to_string(publisher);
    command_topic_ = base_ + "/cmd";
    identity_response_ = base_ + "/identity/response/";
    custody_response_ = base_ + "/custody/response";
    grants_.clear(); custody_owner_ = 0; custody_sent_ = 0;
    parts_.clear(); receiving_since_ = 0;
    manual_request_.clear(); manual_received_ = manual_sent_ = 0;
    trust_request_ = {}; trust_payload_.clear(); trust_sent_ = 0;
    return modem.mqttSubscribe((identity_response_ + "#").c_str()) && modem.mqttSubscribe(custody_response_.c_str());
}

bool MqttIdentityTransport::receive(const char* topic, const char* payload) {
    if (base_.empty()) return false;
    const std::string target = topic ? topic : "";
    const bool command = target == command_topic_;
    if (!command && target.compare(0, identity_response_.size(), identity_response_) && target != custody_response_) return false;
    JsonDocument packet;
    if (!payload || std::strlen(payload) > 1024 || deserializeJson(packet, payload)) return !command;
    if (command) {
        if (packet["kind"] == "public_tls_trust") {
            mqttidentity::PublicTrust request;
            if (manual_request_.empty() && mqttidentity::readPublicTrust(packet.as<JsonObjectConst>(), request) &&
                    request.deployment == deployment_) {
                if (trust_request_.request_id != request.request_id) trust_sent_ = 0;
                trust_request_ = std::move(request);
            }
            return true;
        }
        if (packet["kind"] != "certificate_renewal") return false;
        if (!trust_request_.request_id.empty() || mqttidentity::publicTrustInProgress(last_epoch_)) return true;
        const std::string identifier = packet["request_id"] | "", uid = packet["device_uid"] | "";
        const std::string expected = packet["expected_fingerprint"] | "";
        if (isHex(identifier, 32) && isHex(uid, 12) && isHex(expected, 64)) {
            if (identifier != manual_request_ || uid != manual_uid_ || expected != manual_expected_) {
                parts_.clear();
                receiving_since_ = manual_sent_ = 0;
            }
            manual_request_ = identifier;
            manual_uid_ = uid;
            manual_expected_ = expected;
            manual_received_ = millis();
        }
        return true;
    }
    if (target == custody_response_) {
        if (packet["request_id"] == custody_request_ && packet["owner_id"] == custody_owner_ &&
            packet["owner_uid"] == custody_uid_ && packet["state"] == "authorized") {
            if (grants_.size() < 254) grants_.push_back({custody_owner_, custody_uid_});
            custody_owner_ = 0;
        }
        return true;
    }
    const std::string identifier = packet["request_id"] | "";
    const bool manual = !manual_request_.empty();
    const bool public_trust = !trust_request_.request_id.empty() && identifier == trust_request_.request_id;
    if (identifier.empty() || (!public_trust && identifier != (manual ? manual_request_ : mqttidentity::requestId()))) return true;
    const unsigned total = packet["total"] | 0U, index = packet["index"] | 65535U, length = packet["length"] | 0U;
    const std::string digest = packet["sha256"] | "";
    const char* encoded = packet["chunk"] | "";
    if (!total || total > 52 || !length || length > 24576 || total != (length + 479) / 480 || index >= total || digest.size() != 64 || strlen(encoded) > 640) return true;
    if (!receiving_since_) {
        fragment_request_ = identifier; parts_.resize(total); digest_ = digest;
        total_bytes_ = length; receiving_since_ = millis() ? millis() : 1;
    }
    if (fragment_request_ != identifier || parts_.size() != total || digest_ != digest || total_bytes_ != length) return true;
    unsigned char decoded[480]; size_t decoded_size = 0;
    if (mbedtls_base64_decode(decoded, sizeof(decoded), &decoded_size, reinterpret_cast<const unsigned char*>(encoded), strlen(encoded)) ||
        decoded_size != std::min(480U, length - index * 480)) return true;
    const std::string part(reinterpret_cast<const char*>(decoded), decoded_size);
    if (!parts_[index].empty() && parts_[index] != part) return true;
    parts_[index] = part;
    if (std::any_of(parts_.begin(), parts_.end(), [](const std::string& value) { return value.empty(); })) return true;
    std::string content; content.reserve(length);
    for (const auto& value : parts_) content += value;
    if (sha256(content) == digest_) {
        if (public_trust) trust_payload_ = std::move(content);
        else if (mqttidentity::stage(content.c_str(), content.size(), false, manual_request_, manual_expected_))
            credential_ready_ = true;
    }
    parts_.clear(); receiving_since_ = 0;
    return true;
}

bool MqttIdentityTransport::tick(Nbiot& modem, uint32_t epoch) {
    last_epoch_ = epoch;
    if (credential_ready_) { credential_ready_ = false; return true; }
    if (receiving_since_ && uint32_t(millis() - receiving_since_) > 600000) { parts_.clear(); receiving_since_ = 0; }
    const uint32_t now = millis();
    if (!trust_request_.request_id.empty() && (!epoch || trust_request_.expires_at <= epoch)) {
        trust_request_ = {};
        trust_payload_.clear();
    }
    if (!trust_payload_.empty()) {
        JsonDocument message;
        mqttidentity::PublicTrust candidate;
        const bool matching = !deserializeJson(message, trust_payload_) && message["kind"] == "public_tls_trust" &&
            mqttidentity::readPublicTrust(message.as<JsonObjectConst>(), candidate) &&
            candidate.request_id == trust_request_.request_id && candidate.device_uid == trust_request_.device_uid &&
            candidate.deployment == trust_request_.deployment && candidate.probe_port == trust_request_.probe_port &&
            candidate.expires_at == trust_request_.expires_at && candidate.candidate_fingerprint == trust_request_.candidate_fingerprint &&
            candidate.next_root_fingerprint == trust_request_.next_root_fingerprint;
        trust_payload_.clear();
        if (matching && mqttidentity::stagePublicTrust(candidate, server_ca_, epoch)) return true;
    }
    if (!trust_request_.request_id.empty()) {
        if (trust_sent_ && uint32_t(now - trust_sent_) < 30000) return false;
        std::string client_fingerprint;
        bool can_renew = false;
        if (!mqttidentity::renewalStatus(trust_request_.device_uid, client_fingerprint, can_renew)) return false;
        const auto stored = mqttidentity::publicTrust();
        JsonDocument document;
        document["request_id"] = trust_request_.request_id;
        if (stored.request_id == trust_request_.request_id) {
            if (stored.state != mqttidentity::TrustState::PREPARED || stored.client_fingerprint != client_fingerprint ||
                stored.old_ca != server_ca_ || stored.candidate_fingerprint != trust_request_.candidate_fingerprint ||
                stored.next_root_fingerprint != trust_request_.next_root_fingerprint ||
                mqttcredentials::serverRootFingerprint(stored.next_ca, epoch) != stored.next_root_fingerprint) return false;
            document["trust_state"] = "prepared";
            document["client_fingerprint"] = client_fingerprint;
            document["candidate_fingerprint"] = stored.candidate_fingerprint;
            document["next_root_fingerprint"] = stored.next_root_fingerprint;
        } else {
            if (!can_renew) return false;
            document["trust_state"] = "requested";
        }
        trust_sent_ = now;
        publish(modem, base_ + "/identity/request", document);
        return false;
    }
    // La prueba y el recibo deben corresponder a la misma hoja cliente.
    if (mqttidentity::publicTrustInProgress(epoch)) {
        if (!manual_request_.empty()) {
            manual_request_.clear();
            parts_.clear();
            receiving_since_ = 0;
        }
        return false;
    }
    if (!manual_request_.empty() && uint32_t(now - manual_received_) > 600000) {
        manual_request_.clear(); manual_expected_.clear();
        parts_.clear(); receiving_since_ = 0;
    }
    const bool manual = !manual_request_.empty();
    std::string installed;
    bool can_renew = false;
    if (manual) {
        if ((manual_sent_ && uint32_t(now - manual_sent_) < 30000) ||
                !mqttidentity::renewalStatus(manual_uid_, installed, can_renew)) return false;
        manual_sent_ = now;
        if (installed != manual_expected_) {
            JsonDocument receipt;
            receipt["request_id"] = manual_request_;
            receipt["installed_fingerprint"] = installed;
            publish(modem, base_ + "/identity/request", receipt);
            return false;
        }
        if (!can_renew) return false;
    } else {
        if (!mqttidentity::renewalDue(epoch) || (renewal_sent_ && uint32_t(now - renewal_sent_) < 3600000) ||
            !mqttidentity::renewalStatus({}, installed, can_renew) || !can_renew) return false;
        renewal_sent_ = now;
    }
    std::string csr;
    if (!mqttidentity::request(csr)) return false;
    const auto begin = csr.find('\n'), end = csr.find("-----END");
    if (begin == std::string::npos || end == std::string::npos || end <= begin) return false;
    std::string der = csr.substr(begin + 1, end - begin - 1);
    der.erase(std::remove(der.begin(), der.end(), '\n'), der.end());
    der.erase(std::remove(der.begin(), der.end(), '\r'), der.end());
    JsonDocument document;
    document["request_id"] = manual ? manual_request_ : mqttidentity::requestId();
    document["csr_der"] = der;
    if (manual) document["expected_fingerprint"] = manual_expected_;
    else document["previous_fingerprint"] = installed;
    publish(modem, base_ + "/identity/request", document);
    return false;
}

MqttIdentityTransport::Permission MqttIdentityTransport::custody(Nbiot& modem, const char* topic, const char* payload) {
    const std::string target = topic ? topic : "";
    const auto marker = target.find("/register/");
    if (marker == std::string::npos) return Permission::ALLOWED;
    const auto previous = target.rfind('/', marker - 1);
    if (previous == std::string::npos) return Permission::DENIED;
    const unsigned owner = std::strtoul(target.substr(previous + 1, marker - previous - 1).c_str(), nullptr, 10);
    if (owner == publisher_) return Permission::ALLOWED;
    JsonDocument document;
    if (!owner || owner > 254 || deserializeJson(document, payload) || document["node_id"] != owner) return Permission::DENIED;
    const std::string uid = document["device_uid"] | "";
    if (uid.size() != 12) return Permission::DENIED;
    for (const auto& grant : grants_) if (grant.owner == owner && grant.uid == uid) return Permission::ALLOWED;
    if (custody_owner_ != owner || custody_uid_ != uid) {
        custody_owner_ = owner; custody_uid_ = uid; custody_request_ = nonce(); custody_sent_ = 0;
    }
    if (!custody_sent_ || uint32_t(millis() - custody_sent_) >= 10000) {
        JsonDocument request;
        request["request_id"] = custody_request_; request["owner_id"] = owner; request["owner_uid"] = uid;
        publish(modem, base_ + "/custody/request", request); custody_sent_ = millis();
    }
    return Permission::PENDING;
}
