// Identidad MQTT local, separada del config.json y de las claves LoRa.
#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <string>

#include "configstore.h"

namespace mqttidentity {
enum class LoadResult { MISSING, INVALID, READY };
struct Attempt {
    std::string token;
    bool pending = false;
};
struct Bundle {
    std::string certificate, server_ca, fingerprint;
    Attempt attempt;
    unsigned slot = 0;
    bool initial = false;
    bool uploaded = false;
};
enum class TrustState { NONE, STAGED, PROBED, PREPARED, ACTIVATED };
struct PublicTrust {
    std::string request_id, device_uid, deployment, candidate_fingerprint, next_root_fingerprint;
    std::string old_ca, next_ca, client_fingerprint, retired_ca_file;
    uint32_t expires_at = 0;
    uint16_t probe_port = 0;
    TrustState state = TrustState::NONE;
};
bool begin();
bool request(std::string& csr);
bool replacementRequest(std::string& csr);
bool replacementKey(std::string& private_key);
struct ReplacementCredentials {
    std::string request_id, deployment_id, broker, certificate, issuer_root, server_ca, fingerprint;
    uint16_t port = 0;
};
bool stageReplacement(const configstore::ReplacementReceipt& receipt, const std::string& prepare_hash,
                      const ReplacementCredentials& credentials, uint32_t now);
bool prepareReplacementRelease(const configstore::ReplacementReceipt& receipt, const std::string& prepare_hash,
                               const std::string& commit_hash);
bool replacementResumeIdentity(const configstore::ReplacementReceipt& receipt, const std::string& request_id,
                               const std::string& deployment, const std::string& fingerprint);
bool prepareReplacementResume(const configstore::ReplacementReceipt& receipt, const std::string& fingerprint,
                              const std::string& commit_hash);
bool replacementReleaseMatches(const configstore::ReplacementReceipt& receipt, const std::string& commit_hash);
bool stage(const char* content, size_t length, bool usb, const std::string& manual_request = {},
           const std::string& expected_fingerprint = {});
LoadResult load(const char* deployment, const char* broker, uint16_t port, uint32_t now,
                bool pending, Bundle& bundle, std::string& private_key, const std::string& trust_override = {});
bool connected(const Attempt& attempt);
void deferPending(const Attempt& attempt);
bool uploaded(const Attempt& attempt);
void status(JsonObject output);
bool renewalDue(uint32_t now);
bool renewalStatus(const std::string& uid, std::string& fingerprint, bool& can_renew);
bool readPublicTrust(JsonObjectConst data, PublicTrust& plan);
PublicTrust publicTrust();
bool publicTrustInProgress(uint32_t now);
bool stagePublicTrust(const PublicTrust& plan, const std::string& connected_ca, uint32_t now);
bool recordPublicTrust(const std::string& request_id, TrustState state, const std::string& client_fingerprint);
bool acknowledgeRetiredPublicCa(const std::string& request_id, const std::string& filename);
std::string requestId();
std::string usbRequestId();
bool reset();
}
