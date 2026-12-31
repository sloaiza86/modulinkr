// ModuLinkr, comisionamiento por USB serial (implementación)

#include "commission.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <mbedtls/base64.h>
#include <mbedtls/md.h>

#include <atomic>
#include <cstdlib>
#include <memory>
#include <cstring>
#include <new>

#include "configstore.h"
#include "device_identity.h"
#include "remote_config_backup.h"
#include <mbedtls/platform_util.h>
#include "rak_maintenance.h"
#include "mqtt_identity.h"
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

namespace commission {

namespace {

constexpr uint8_t  kProtoVersion   = 1;
constexpr size_t   kMaxConfigLen   = 16384;  // techo del JSON aceptado
constexpr uint32_t kRxIdleTimeoutMs = 10000; // inactividad máxima en PUT

Identity g_id;
const char* (*g_prepare_samples)(uint8_t proposed_origin) = nullptr;

// Línea de comando en construcción.
char   g_line[160];
size_t g_line_len = 0;
bool g_discard_line = false;

// Respuesta en UNA escritura, \n incluido: los logs de otras tareas (la
// del NB-IoT en el núcleo 0) no pueden partir la línea.
void respond(const char* line) {
    char buf[2048];
    const size_t n = strnlen(line, sizeof(buf) - 2);
    memcpy(buf, line, n);
    buf[n] = '\n';
    Serial.write(reinterpret_cast<const uint8_t*>(buf), n + 1);
}

void respondErr(const char* msg) {
    char buf[160];
    snprintf(buf, sizeof(buf), "CFG:ERR %s", msg);
    respond(buf);
}

// sha256 con la API mbedtls_md (estable entre mbedtls 2.x y 3.x).
bool sha256(const uint8_t* data, size_t len, uint8_t out[32]) {
    const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (info == nullptr) return false;
    return mbedtls_md(info, data, len, out) == 0;
}

int hexVal(char ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

bool parseSha256Hex(const char* hex, uint8_t out[32]) {
    if (strlen(hex) != 64) return false;
    for (size_t i = 0; i < 32; ++i) {
        const int hi = hexVal(hex[2 * i]);
        const int lo = hexVal(hex[2 * i + 1]);
        if (hi < 0 || lo < 0) return false;
        out[i] = static_cast<uint8_t>((hi << 4) | lo);
    }
    return true;
}

void handleHello() {
    JsonDocument doc;
    doc["proto"]      = kProtoVersion;
    char uid[13]; deviceid::text(deviceid::own().uid,6,uid);
    doc["device_uid"] = uid;
    doc["identity_ready"] = deviceid::ready();
    doc["mqtt_identity_version"] = 1;
    doc["usb_config_status"] = 1;
    doc["usb_config_backup_ack"] = 1;
    doc["usb_config_backup_pending"] = configstore::usbBackupPending();
    doc["usb_config_backup_recovery_required"] = configstore::usbBackupNeedsRecovery();
    if (g_id.configured && deviceid::ready()) doc["usb_remote_backup_key"] = 1;
    doc["usb_replacement_status"] = 1;
    if (g_id.replacement_permit) doc["usb_replacement_network"] = 1;
    if (g_id.replacement_mqtt.catalog) {
        doc["usb_replacement_mqtt"] = 1;
        doc["usb_replacement_mqtt_resume"] = 1;
    }
    if (g_id.configured && g_id.replacement_authority_installed && g_id.install_replacement_authority) {
        doc["replacement_authority_installed"] = g_id.replacement_authority_installed();
    }
    mqttidentity::status(doc["mqtt"].to<JsonObject>());
    doc["fw"]         = g_id.fw_name;
    doc["version"]    = g_id.fw_version;
    // Qué schemas del config.json sabe cargar este firmware. Lo usa el
    // asistente del visor para no generar un config que el nodo va a
    // rechazar, en vez de descubrirlo tras escribirlo y revertirlo.
    doc["schemas"]    = cfg::kSupportedSchemas;
    doc["configured"] = g_id.configured;
    doc["rak_maintenance"] = 1;
    doc["rak"]["version"] = rak::version();
    doc["rak"]["state"] = rak::stateName(rak::classify(rak::version()));
    doc["rak"]["approved"] = rak::approved();
    doc["rak"]["recoverable"] = rak::busy();
    doc["rak"]["target_version"] = rakpolicy::target;
    if (g_id.configured && g_id.config != nullptr) {
        doc["node_id"] = g_id.config->node_id;
        doc["type"]    = g_id.config->super_node ? "super_node" : "node";
        doc["name"]    = g_id.config->node_name;
    } else {
        doc["error"] = (g_id.err != nullptr) ? g_id.err : "configuration missing";
    }

    char json[1152];
    const size_t n = serializeJson(doc, json, sizeof(json));
    if (n == 0 || n >= sizeof(json)) {
        respondErr("identity serialization failed");
        return;
    }
    char line[1168];
    snprintf(line, sizeof(line), "CFG:HELLO %s", json);
    respond(line);
}

volatile bool mqtt_request_busy = false;
void mqttRequestWorker(void*) {
    std::string csr;
    if (!mqttidentity::request(csr)) respondErr("mqtt_identity_unavailable");
    else {
        size_t length = 0;
        std::string encoded(4 * ((csr.size() + 2) / 3) + 1, '\0');
        if (mbedtls_base64_encode(reinterpret_cast<unsigned char*>(&encoded[0]), encoded.size(), &length,
            reinterpret_cast<const unsigned char*>(csr.data()), csr.size())) respondErr("mqtt_request_encoding_failed");
        else { encoded.resize(length); respond((std::string("CFG:MQTT.CSR ") + mqttidentity::usbRequestId() + " " + encoded).c_str()); }
    }
    mqtt_request_busy = false;
    vTaskDelete(nullptr);
}

void handleMqttRequest() {
    if (mqtt_request_busy) { respondErr("mqtt_identity_busy"); return; }
    mqtt_request_busy = true;
    if (xTaskCreatePinnedToCore(mqttRequestWorker, "mqtt_identity", 12288, nullptr, 1, nullptr, 0) != pdPASS) {
        mqtt_request_busy = false; respondErr("mqtt_identity_memory_unavailable");
    }
}

void handleMqttInstall(const char* args);

void sendConfigurationData(char* text, size_t len, const char* prefix) {
    if (text == nullptr) {
        respondErr("configuration missing from flash");
        return;
    }

    // base64 en una sola línea con prefijo y \n, para una única escritura
    // (la respuesta supera el buffer de respond()).
    const size_t b64_cap = 4 * ((len + 2) / 3) + 1;
    const size_t prefix_len = strlen(prefix);
    const size_t line_cap = prefix_len + b64_cap + 1;
    char* line = static_cast<char*>(malloc(line_cap));
    if (line == nullptr) {
        free(text);
        respondErr("insufficient memory for response");
        return;
    }
    memcpy(line, prefix, prefix_len);
    size_t b64_len = 0;
    const int rc = mbedtls_base64_encode(
        reinterpret_cast<unsigned char*>(line + prefix_len), b64_cap, &b64_len,
        reinterpret_cast<const unsigned char*>(text), len);
    free(text);
    if (rc != 0) {
        free(line);
        respondErr("base64 encoding failed");
        return;
    }
    line[prefix_len + b64_len] = '\n';
    Serial.write(reinterpret_cast<const uint8_t*>(line), prefix_len + b64_len + 1);
    free(line);
}

void handleGet() {
    size_t len = 0;
    char* text = configstore::read(len);
    sendConfigurationData(text, len, "CFG:DATA ");
}

void handleReplacementGet() {
    size_t len = 0;
    configstore::ReplacementReceipt receipt;
    char* text = configstore::readHeldReplacement(len, receipt);
    sendConfigurationData(text, len, "CFG:REPLACEMENT.DATA ");
}

void handleReplacementStatus() {
    using configstore::ReplacementState;
    const auto state = configstore::replacementState();
    configstore::ReplacementReceipt receipt;
    const char* outcome = "blocked";
    if (state == ReplacementState::None) {
        outcome = configstore::releasedReplacementReceipt(receipt) ? "released" : "none";
    } else if (state == ReplacementState::Held) {
        size_t len = 0;
        if (char* bytes = configstore::readHeldReplacement(len, receipt)) {
            free(bytes);
            outcome = "held";
        }
    }
    const auto device = deviceid::own();
    char uid[13], line[392], network[94] = {};
    deviceid::text(device.uid, sizeof(device.uid), uid);
    replacement::BootEvidence evidence;
    if (!strcmp(outcome, "held") && g_id.replacement_evidence
            && g_id.replacement_evidence(evidence) && evidence.bootId == device.boot) {
        char nonce[33], catalog[17];
        deviceid::text(evidence.nonce.data(), evidence.nonce.size(), nonce);
        deviceid::text(evidence.catalogTag.data(), evidence.catalogTag.size(), catalog);
        snprintf(network, sizeof(network), ",\"network_nonce\":\"%s\",\"catalog_tag\":\"%s\"", nonce, catalog);
    }
    snprintf(line, sizeof(line),
        "CFG:REPLACEMENT.STATUS {\"device_uid\":\"%s\",\"boot_id\":%lu,\"origin\":%u,"
        "\"operation_id\":\"%s\",\"config_hash\":\"%s\",\"state\":\"%s\"%s}",
        uid, static_cast<unsigned long>(device.boot), unsigned(receipt.origin), receipt.operation_id,
        receipt.config_hash, outcome, network);
    respond(line);
}

// Recepción bloqueante de `len` bytes con timeout de inactividad.
bool readPayload(uint8_t* buf, size_t len) {
    size_t   got  = 0;
    uint32_t last = millis();
    while (got < len) {
        const int c = Serial.read();
        if (c >= 0) {
            buf[got++] = static_cast<uint8_t>(c);
            last = millis();
        } else {
            if (millis() - last > kRxIdleTimeoutMs) return false;
            delay(1);
        }
    }
    return true;
}

bool readReplacementPayload(const char* args, uint8_t* payload, size_t size) {
    unsigned long length;
    char hex[65], extra;
    uint8_t expected[32], actual[32];
    if (sscanf(args, "%lu %64s %c", &length, hex, &extra) != 2 || length != size
            || !parseSha256Hex(hex, expected)) {
        respondErr("replacement_permit_request_invalid");
        return false;
    }
    respond("CFG:READY");
    if (!readPayload(payload, size) || !sha256(payload, size, actual)
            || memcmp(expected, actual, sizeof(actual))) {
        respondErr("replacement_permit_payload_invalid");
        return false;
    }
    return true;
}

void handleReplacementPermit(const char* args) {
    constexpr size_t keySize = replacement::AuthorityKey{}.size();
    uint8_t payload[keySize + replacement::kPermitBytes];
    if (!g_id.replacement_permit || rak::busy()
            || configstore::replacementState() != configstore::ReplacementState::Held) {
        respondErr("replacement_permit_request_invalid");
        return;
    }
    if (!readReplacementPayload(args, payload, sizeof(payload))) return;
    if (const char* error = g_id.replacement_permit(payload, payload + keySize)) respondErr(error);
    else respond("CFG:REPLACEMENT.PERMIT.OK");
}

void handleReplacementAuthority(const char* args) {
    constexpr size_t uidSize = replacement::Uid{}.size();
    uint8_t payload[uidSize + replacement::AuthorityKey{}.size()];
    if (!g_id.configured || !g_id.install_replacement_authority || rak::busy()) {
        respondErr("replacement_authority_unavailable");
        return;
    }
    if (!readReplacementPayload(args, payload, sizeof(payload))) return;
    if (g_id.install_replacement_authority(payload, payload + uidSize)) respond("CFG:REPLACEMENT.AUTHORITY.OK");
    else respondErr("replacement_authority_mismatch");
}

constexpr size_t kMaxReplacementMqttPayload = 24576;
std::atomic<bool> replacement_mqtt_busy{false};

enum class ReplacementMqttAction { Csr, Probe, Prepare, Commit, ResumeChallenge, ResumeProof, ResumeCommit };

struct ReplacementMqttJob {
    ReplacementMqttAction action;
    std::unique_ptr<uint8_t, decltype(&free)> bytes{nullptr, free};
    size_t length = 0;
};

bool replacementMqttAvailable() {
    return g_id.replacement_mqtt.catalog && !g_id.configured && !mqtt_request_busy && !rak::busy() &&
        configstore::replacementState() == configstore::ReplacementState::Held;
}

std::string replacementBase64(const std::string& value) {
    std::string encoded(4 * ((value.size() + 2) / 3) + 1, '\0');
    size_t length = 0;
    if (mbedtls_base64_encode(reinterpret_cast<unsigned char*>(&encoded[0]), encoded.size(), &length,
                reinterpret_cast<const unsigned char*>(value.data()), value.size())) return {};
    encoded.resize(length);
    return encoded;
}

void replacementMqttWorker(void* context) {
    {
        std::unique_ptr<ReplacementMqttJob> job(static_cast<ReplacementMqttJob*>(context));
        if (job->action == ReplacementMqttAction::Csr) {
            std::string request_id, tag, csr;
            if (const char* error = mqttreplacement::request(g_id.replacement_mqtt, request_id, tag, csr)) {
                respondErr(error);
            } else {
                const auto encoded = replacementBase64(csr);
                if (encoded.empty()) respondErr("replacement_mqtt_csr_encoding_failed");
                else respond((std::string("CFG:REPLACEMENT.MQTT.CSR ") + request_id + " " + tag +
                              " " + encoded).c_str());
            }
        } else if (job->action == ReplacementMqttAction::ResumeChallenge) {
            std::string request_id, tag, nonce;
            if (const char* error = mqttreplacement::resumeChallenge(g_id.replacement_mqtt, request_id, tag, nonce))
                respondErr(error);
            else respond((std::string("CFG:REPLACEMENT.MQTT.RESUME ") + request_id + " " + tag + " " + nonce).c_str());
        } else if (job->action == ReplacementMqttAction::ResumeProof) {
            std::string signature;
            if (const char* error = mqttreplacement::proveResume(g_id.replacement_mqtt,
                    reinterpret_cast<const char*>(job->bytes.get()), job->length, signature)) respondErr(error);
            else respond((std::string("CFG:REPLACEMENT.MQTT.RESUME.ACK ") + signature).c_str());
        } else if (job->action == ReplacementMqttAction::Commit || job->action == ReplacementMqttAction::ResumeCommit) {
            bool restart = false;
            const bool resuming = job->action == ReplacementMqttAction::ResumeCommit;
            const auto apply = resuming ? mqttreplacement::commitResume : mqttreplacement::commit;
            const auto* error = apply(g_id.replacement_mqtt, reinterpret_cast<const char*>(job->bytes.get()),
                                      job->length, restart);
            if (error) respondErr(error);
            else respond(resuming ? "CFG:REPLACEMENT.MQTT.RESUME.COMMIT.OK" : "CFG:REPLACEMENT.MQTT.COMMIT.OK");
            if (restart) {
                Serial.flush();
                delay(250);
                ESP.restart();
            }
        } else {
            const bool cutover = job->action == ReplacementMqttAction::Prepare;
            std::string signature;
            const auto* error = mqttreplacement::prove(g_id.replacement_mqtt, cutover,
                reinterpret_cast<const char*>(job->bytes.get()), job->length, signature);
            if (error) respondErr(error);
            else respond(((cutover ? std::string("CFG:REPLACEMENT.MQTT.CUTOVER_ACK ")
                                   : std::string("CFG:REPLACEMENT.MQTT.ACK ")) + signature).c_str());
        }
    }
    replacement_mqtt_busy.store(false);
    vTaskDelete(nullptr);
}

void startReplacementMqttWorker(std::unique_ptr<ReplacementMqttJob> job) {
    if (replacement_mqtt_busy.exchange(true)) { respondErr("replacement_mqtt_busy"); return; }
    auto* context = job.release();
    if (xTaskCreatePinnedToCore(replacementMqttWorker, "mqtt_replace", 16384, context, 1, nullptr, 1) != pdPASS) {
        delete context;
        replacement_mqtt_busy.store(false);
        respondErr("replacement_mqtt_memory_unavailable");
    }
}

void handleReplacementMqtt(ReplacementMqttAction action, const char* args = nullptr) {
    const bool released = (action == ReplacementMqttAction::Commit || action == ReplacementMqttAction::ResumeCommit) &&
        !mqtt_request_busy && !rak::busy() &&
        g_id.replacement_mqtt.catalog && configstore::replacementState() == configstore::ReplacementState::None;
    if (!released && !replacementMqttAvailable()) { respondErr("replacement_mqtt_unavailable"); return; }
    auto job = std::unique_ptr<ReplacementMqttJob>(new (std::nothrow) ReplacementMqttJob);
    if (!job) { respondErr("replacement_mqtt_memory_unavailable"); return; }
    job->action = action;
    if (args) {
        unsigned long length = 0;
        char hash[65] = {}, extra;
        uint8_t expected[32], actual[32];
        if (sscanf(args, "%lu %64s %c", &length, hash, &extra) != 2 || !length ||
                length > kMaxReplacementMqttPayload || !parseSha256Hex(hash, expected)) {
            respondErr("replacement_mqtt_request_invalid");
            return;
        }
        job->bytes.reset(static_cast<uint8_t*>(malloc(length)));
        if (!job->bytes) { respondErr("replacement_mqtt_memory_unavailable"); return; }
        job->length = length;
        respond("CFG:READY");
        if (!readPayload(job->bytes.get(), length) || !sha256(job->bytes.get(), length, actual) ||
                memcmp(expected, actual, sizeof(actual))) {
            respondErr("replacement_mqtt_payload_invalid");
            return;
        }
    }
    startReplacementMqttWorker(std::move(job));
}

void handleReplacementMqttCatalog() {
    if (!replacementMqttAvailable()) { respondErr("replacement_mqtt_unavailable"); return; }
    std::string catalog;
    if (const char* error = mqttreplacement::catalog(g_id.replacement_mqtt, catalog)) {
        respondErr(error);
        return;
    }
    const auto encoded = replacementBase64(catalog);
    if (encoded.empty()) { respondErr("replacement_mqtt_catalog_invalid"); return; }
    const auto reply = "CFG:REPLACEMENT.MQTT.CATALOG " + encoded + "\n";
    Serial.write(reinterpret_cast<const uint8_t*>(reply.data()), reply.size());
}

void handleMqttInstall(const char* args) {
    unsigned long length = 0; char digest[65] = {}; uint8_t expected[32], actual[32];
    if (mqtt_request_busy || sscanf(args, "%lu %64s", &length, digest) != 2 || !length || length > 24576 || !parseSha256Hex(digest, expected)) {
        respondErr("mqtt_install_request_invalid"); return;
    }
    auto* content = static_cast<uint8_t*>(malloc(length + 1));
    if (!content) { respondErr("mqtt_identity_memory_unavailable"); return; }
    respond("CFG:READY");
    const bool transferred = readPayload(content, length);
    content[length] = 0;
    const bool valid = transferred && sha256(content, length, actual) && !memcmp(expected, actual, sizeof(actual)) &&
        mqttidentity::stage(reinterpret_cast<const char*>(content), length, true);
    free(content);
    if (valid) respond("CFG:MQTT.OK");
    else respondErr("mqtt_identity_install_rejected");
}

bool lowerHex(const char* value, size_t length) {
    if (strlen(value) != length) return false;
    for (size_t i = 0; i < length; ++i)
        if (!(value[i] >= '0' && value[i] <= '9') && !(value[i] >= 'a' && value[i] <= 'f')) return false;
    return true;
}

void handleConfigStatus() {
    if (!configstore::receiptAvailable()) { respondErr("status_unavailable"); return; }
    const auto& receipt = configstore::usbReceipt();
    const char* state = "unconfirmed";
    using configstore::UsbState;
    switch (receipt.state) {
        case UsbState::None: state = "none"; break;
        case UsbState::Saved: state = "saved"; break;
        case UsbState::Confirmed: state = "confirmed"; break;
        case UsbState::Reverted: state = "reverted"; break;
        default: break;
    }
    char uid[13], line[360];
    deviceid::text(deviceid::own().uid, 6, uid);
    snprintf(line, sizeof(line),
        "CFG:CONFIG.STATUS {\"device_uid\":\"%s\",\"operation_id\":\"%s\",\"config_hash\":\"%s\","
        "\"origin\":%u,\"state\":\"%s\",\"reason\":\"%s\",\"backup_pending\":%s,\"backup_recovery_required\":%s}",
        uid, receipt.operation_id, receipt.config_hash, unsigned(receipt.origin), state, receipt.reason,
        configstore::usbBackupPending() ? "true" : "false", configstore::usbBackupNeedsRecovery() ? "true" : "false");
    respond(line);
}

void handlePut(const char* args, bool replacement = false) {
    char tokens[160];
    snprintf(tokens, sizeof(tokens), "%s", args);
    char* cursor = nullptr;
    const char* length = strtok_r(tokens, " \t", &cursor);
    const char* sha_hex = strtok_r(nullptr, " \t", &cursor);
    const char* operation = strtok_r(nullptr, " \t", &cursor);
    const bool extra = strtok_r(nullptr, " \t", &cursor) != nullptr;
    const bool tracked = operation && lowerHex(operation, 32);
    auto reject = [&](const char* reason, const char* legacy) {
        if (!tracked) { respondErr(legacy); return; }
        char line[144];
        snprintf(line, sizeof(line), "CFG:ERR %s %s", operation, reason);
        respond(line);
    };
    if (!length || !sha_hex || ((replacement || operation) && !tracked) || extra) {
        reject("invalid_request", "invalid_request"); return;
    }
    if (!replacement && configstore::replacementState() != configstore::ReplacementState::None) {
        reject("replacement_configuration_held", "replacement_configuration_held"); return;
    }
    if (rak::busy() || !rak::approved()) {
        reject("radio_unavailable", "RAK firmware not approved; prepare radio before configuration"); return;
    }
    char* end = nullptr;
    const unsigned long len = strtoul(length, &end, 10);
    if (*length < '0' || *length > '9' || *end || !len || len > kMaxConfigLen) {
        reject("length_out_of_range", "length out of range (1-16384)"); return;
    }
    uint8_t expected[32], digest[32];
    if ((tracked && !lowerHex(sha_hex, 64)) || !parseSha256Hex(sha_hex, expected)) {
        reject("invalid_hash", "malformed sha256 (expected 64 hex characters)"); return;
    }
    if (tracked && !strcmp(operation, configstore::usbReceipt().operation_id)) {
        reject("operation_id_used", "operation_id_used"); return;
    }
    if (configstore::usbBackupPending() && (replacement || !tracked || !configstore::usbBackupNeedsRecovery())) {
        reject("usb_config_backup_pending", "usb_config_backup_pending"); return;
    }
    auto* buf = static_cast<uint8_t*>(malloc(len + 1));
    if (!buf) { reject("memory_unavailable", "insufficient memory for payload"); return; }
    char line[96];
    if (tracked) snprintf(line, sizeof(line), "CFG:READY %s", operation);
    respond(tracked ? line : "CFG:READY");
    if (!readPayload(buf, len)) {
        free(buf); reject("payload_timeout", "payload receive timeout"); return;
    }
    buf[len] = '\0';
    if (!sha256(buf, len, digest) || memcmp(digest, expected, sizeof(digest)) != 0) {
        free(buf); reject("hash_mismatch", "sha256 mismatch, transfer corrupted"); return;
    }
    auto* tmp = new (std::nothrow) cfg::Config();
    if (!tmp) { free(buf); reject("memory_unavailable", "insufficient memory for validation"); return; }
    char err[96];
    const bool valid = cfg::load(reinterpret_cast<const char*>(buf), *tmp, err, sizeof(err));
    const uint8_t origin = valid ? tmp->node_id : 0;
    const bool usb_backup_pending = configstore::usbBackupPending();
    const bool would_strand_backup = valid && g_id.configured && g_id.config &&
        (usb_backup_pending || configstore::hasConfirmedRemoteBackup()) &&
        (origin != g_id.config->node_id || strcmp(tmp->deployment_id, g_id.config->deployment_id));
    delete tmp;
    if (!valid) { free(buf); reject("invalid_configuration", err); return; }
    if (would_strand_backup) {
        free(buf);
        const auto* reason = usb_backup_pending ? "usb_config_backup_pending" : "remote_backup_delivery_pending";
        reject(reason, reason);
        return;
    }
    if (replacement) {
        configstore::ReplacementReceipt receipt;
        memcpy(receipt.operation_id, operation, sizeof(receipt.operation_id));
        memcpy(receipt.config_hash, sha_hex, sizeof(receipt.config_hash));
        receipt.origin = origin;
        const char* failure = configstore::saveHeldReplacement(reinterpret_cast<const char*>(buf), len, receipt);
        free(buf);
        if (failure) {
            reject(failure, failure);
            if (configstore::replacementState() == configstore::ReplacementState::None) return;
        } else {
            snprintf(line, sizeof(line), "CFG:OK %s held", operation);
            respond(line);
        }
        Serial.flush();
        delay(300);
        ESP.restart();
        return;
    }
    if (const char* reason = g_prepare_samples(origin)) {
        free(buf); reject(reason, reason); return;
    }
    configstore::UsbReceipt receipt;
    if (tracked) {
        memcpy(receipt.operation_id, operation, sizeof(receipt.operation_id));
        memcpy(receipt.config_hash, sha_hex, sizeof(receipt.config_hash));
        receipt.origin = origin;
    }
    bool guarded = false;
    const char* failure = configstore::saveCandidate(reinterpret_cast<const char*>(buf), len,
                                                      tracked ? &receipt : nullptr, guarded);
    free(buf);
    if (failure) {
        reject(failure, failure);
        if (strcmp(failure, "save_interrupted") != 0) return;
    } else if (tracked) {
        snprintf(line, sizeof(line), "CFG:OK %s saved", operation);
        respond(line);
    } else {
        respond(guarded ? "CFG:OK saved (trial until network confirmation), restarting" : "CFG:OK saved, restarting");
    }
    Serial.flush();
    delay(300);
    ESP.restart();
}

void handleDel() {
    if (configstore::replacementState() != configstore::ReplacementState::None) {
        respondErr("replacement_configuration_held"); return;
    }
    if (rak::busy()) { respondErr("RAK maintenance is active"); return; }
    if (configstore::usbBackupPending()) { respondErr("usb_config_backup_pending"); return; }
    if (configstore::hasConfirmedRemoteBackup()) { respondErr("remote_backup_delivery_pending"); return; }
    if (const char* reason = g_prepare_samples(0)) { respondErr(reason); return; }
    if (!configstore::remove()) {
        respondErr("configuration delete from flash failed");
        return;
    }
    respond("CFG:OK configuration deleted, restarting");
    Serial.flush();
    delay(300);
    ESP.restart();
}

void handleConfigBackup(const char* args, bool acknowledge) {
    if (strlen(args) != 97 || args[32] != ' ') { respondErr("usb_config_backup_request_invalid"); return; }
    char operation[33] = {};
    memcpy(operation, args, 32);
    const char* hash = args + 33;
    if (!lowerHex(operation, 32) || !lowerHex(hash, 64)) { respondErr("usb_config_backup_request_invalid"); return; }
    if (acknowledge) {
        if (configstore::acknowledgeUsbBackup(operation, hash)) respond("CFG:CONFIG.BACKUP.ACK.OK");
        else respondErr("usb_config_backup_ack_rejected");
        return;
    }
    size_t length = 0;
    char* bytes = configstore::readUsbBackup(operation, hash, length);
    if (bytes) sendConfigurationData(bytes, length, "CFG:CONFIG.BACKUP.DATA ");
    else respondErr("usb_config_backup_unavailable");
}

bool remoteBackupDevice(remotebackup::Device& scope) {
    if (!g_id.configured || !g_id.config || !deviceid::ready() ||
            !deviceid::parse(g_id.config->deployment_id, sizeof(scope.deployment), scope.deployment)) return false;
    const auto identity = deviceid::own();
    memcpy(scope.uid, identity.uid, sizeof(scope.uid));
    scope.origin = g_id.config->node_id;
    scope.boot = identity.boot;
    return true;
}

const char* remoteBackupState(configstore::RemoteBackupState state) {
    using State = configstore::RemoteBackupState;
    switch (state) {
        case State::Pending: return "pending";
        case State::Confirmed: return "confirmed";
        case State::Reverted: return "reverted";
        case State::Failed: return "failed";
        case State::Delivered: return "delivered";
        default: return "unknown";
    }
}

void handleRemoteBackupStatus() {
    remotebackup::Device scope;
    if (!configstore::receiptAvailable() || !remoteBackupDevice(scope)) {
        respondErr("remote_backup_status_unavailable");
        return;
    }
    const auto receipt = configstore::remoteBackup(nullptr, scope.deployment, scope.origin);
    char uid[13], operation[33] = {}, digest[65] = {}, line[320];
    deviceid::text(scope.uid, sizeof(scope.uid), uid);
    if (receipt.state != configstore::RemoteBackupState::Unknown) {
        deviceid::text(receipt.operation, sizeof(receipt.operation), operation);
        deviceid::text(receipt.digest, sizeof(receipt.digest), digest);
    }
    snprintf(line, sizeof(line), "CFG:REMOTE.BACKUP.STATUS {\"device_uid\":\"%s\",\"operation_id\":\"%s\","
        "\"config_hash\":\"%s\",\"origin\":%u,\"state\":\"%s\",\"boot_id\":%lu}", uid, operation, digest,
        unsigned(scope.origin), remoteBackupState(receipt.state),
        static_cast<unsigned long>(receipt.boot_id ? receipt.boot_id : scope.boot));
    respond(line);
}

void handleRemoteBackupOperation(const char* value, bool acknowledge) {
    remotebackup::Device scope;
    uint8_t operation[remotebackup::kOperationBytes];
    if (!lowerHex(value, 2 * sizeof(operation)) || !deviceid::parse(value, sizeof(operation), operation) ||
            !remoteBackupDevice(scope)) {
        respondErr("remote_backup_operation_invalid");
        return;
    }
    const auto receipt = configstore::remoteBackup(operation, scope.deployment, scope.origin);
    if (acknowledge) {
        if (receipt.state != configstore::RemoteBackupState::Unknown &&
                configstore::acknowledgeRemoteBackup(operation, scope.origin)) respond("CFG:REMOTE.BACKUP.ACK.OK");
        else respondErr("remote_backup_ack_rejected");
        return;
    }
    if (receipt.state != configstore::RemoteBackupState::Confirmed) {
        respondErr("remote_backup_unavailable");
        return;
    }
    size_t length = 0;
    char* bytes = configstore::readRemoteBackup(operation, length);
    sendConfigurationData(bytes, length, "CFG:REMOTE.BACKUP.DATA ");
}

void handleRemoteBackupKey(const char* value) {
    remotebackup::Device scope;
    remotebackup::Key key{};
    const bool success = remoteBackupDevice(scope) && lowerHex(value, 2 * key.size()) &&
        deviceid::parse(value, key.size(), key.data()) && remotebackup::setKey(scope, key);
    mbedtls_platform_zeroize(key.data(), key.size());
    if (success) respond("CFG:REMOTE.BACKUP.KEY.OK");
    else respondErr("remote_backup_key_rejected");
}

void handleRakBegin(const char* args) {
    unsigned long length = 0;
    char sha_hex[65] = {};
    uint8_t sha[32] = {};
    if (sscanf(args, "%lu %64s", &length, sha_hex) != 2 || !parseSha256Hex(sha_hex, sha)) {
        respondErr("usage: CFG.RAK.BEGIN <len> <sha256hex>"); return;
    }
    rak::startUpload(length, sha);
}

void handleRakData(const char* args) {
    unsigned long offset = 0, length = 0;
    if (sscanf(args, "%lu %lu", &offset, &length) != 2 || !length || length > 1024) {
        respondErr("RAK chunk length invalid (1-1024)"); return;
    }
    uint8_t bytes[1024];
    respond("CFG:READY");
    if (!readPayload(bytes, length)) { respondErr("RAK payload receive timeout"); rak::abort(); return; }
    rak::writeChunk(offset, bytes, length);
}

void handleLine(const char* line) {
    if (replacement_mqtt_busy.load() && strcmp(line, "CFG.HELLO") &&
            strcmp(line, "CFG.REPLACEMENT.STATUS") && strcmp(line, "CFG.REPLACEMENT.GET")) {
        respondErr("replacement_mqtt_busy");
        return;
    }
    if (strncmp(line, "CFG.MQTT.", 9) == 0 && configstore::replacementState() != configstore::ReplacementState::None) {
        respondErr("replacement_configuration_held");
        return;
    }
    if (strcmp(line, "CFG.HELLO") == 0) {
        handleHello();
    } else if (strcmp(line, "CFG.CONFIG.STATUS") == 0) {
        handleConfigStatus();
    } else if (strncmp(line, "CFG.CONFIG.BACKUP.GET ", sizeof("CFG.CONFIG.BACKUP.GET ") - 1) == 0) {
        handleConfigBackup(line + sizeof("CFG.CONFIG.BACKUP.GET ") - 1, false);
    } else if (strncmp(line, "CFG.CONFIG.BACKUP.ACK ", sizeof("CFG.CONFIG.BACKUP.ACK ") - 1) == 0) {
        handleConfigBackup(line + sizeof("CFG.CONFIG.BACKUP.ACK ") - 1, true);
    } else if (strcmp(line, "CFG.REMOTE.BACKUP.STATUS") == 0) {
        handleRemoteBackupStatus();
    } else if (strncmp(line, "CFG.REMOTE.BACKUP.GET ", sizeof("CFG.REMOTE.BACKUP.GET ") - 1) == 0) {
        handleRemoteBackupOperation(line + sizeof("CFG.REMOTE.BACKUP.GET ") - 1, false);
    } else if (strncmp(line, "CFG.REMOTE.BACKUP.ACK ", sizeof("CFG.REMOTE.BACKUP.ACK ") - 1) == 0) {
        handleRemoteBackupOperation(line + sizeof("CFG.REMOTE.BACKUP.ACK ") - 1, true);
    } else if (strncmp(line, "CFG.REMOTE.BACKUP.KEY ", sizeof("CFG.REMOTE.BACKUP.KEY ") - 1) == 0) {
        handleRemoteBackupKey(line + sizeof("CFG.REMOTE.BACKUP.KEY ") - 1);
    } else if (strcmp(line, "CFG.REPLACEMENT.STATUS") == 0) {
        handleReplacementStatus();
    } else if (strcmp(line, "CFG.REPLACEMENT.GET") == 0) {
        handleReplacementGet();
    } else if (strncmp(line, "CFG.REPLACEMENT.PUT ", 20) == 0) {
        handlePut(line + 20, true);
    } else if (strncmp(line, "CFG.REPLACEMENT.PERMIT ", 23) == 0) {
        handleReplacementPermit(line + 23);
    } else if (strncmp(line, "CFG.REPLACEMENT.AUTHORITY ", 26) == 0) {
        handleReplacementAuthority(line + 26);
    } else if (strcmp(line, "CFG.REPLACEMENT.MQTT.CSR") == 0) {
        handleReplacementMqtt(ReplacementMqttAction::Csr);
    } else if (strcmp(line, "CFG.REPLACEMENT.MQTT.CATALOG") == 0) {
        handleReplacementMqttCatalog();
    } else if (strncmp(line, "CFG.REPLACEMENT.MQTT.PROBE ", 27) == 0) {
        handleReplacementMqtt(ReplacementMqttAction::Probe, line + 27);
    } else if (strncmp(line, "CFG.REPLACEMENT.MQTT.PREPARE ", 29) == 0) {
        handleReplacementMqtt(ReplacementMqttAction::Prepare, line + 29);
    } else if (strncmp(line, "CFG.REPLACEMENT.MQTT.COMMIT ", 28) == 0) {
        handleReplacementMqtt(ReplacementMqttAction::Commit, line + 28);
    } else if (strcmp(line, "CFG.REPLACEMENT.MQTT.RESUME") == 0) {
        handleReplacementMqtt(ReplacementMqttAction::ResumeChallenge);
    } else if (strncmp(line, "CFG.REPLACEMENT.MQTT.RESUME.PROVE ", sizeof("CFG.REPLACEMENT.MQTT.RESUME.PROVE ") - 1) == 0) {
        handleReplacementMqtt(ReplacementMqttAction::ResumeProof, line + sizeof("CFG.REPLACEMENT.MQTT.RESUME.PROVE ") - 1);
    } else if (strncmp(line, "CFG.REPLACEMENT.MQTT.RESUME.COMMIT ", sizeof("CFG.REPLACEMENT.MQTT.RESUME.COMMIT ") - 1) == 0) {
        handleReplacementMqtt(ReplacementMqttAction::ResumeCommit, line + sizeof("CFG.REPLACEMENT.MQTT.RESUME.COMMIT ") - 1);
    } else if (strcmp(line, "CFG.GET") == 0) {
        handleGet();
    } else if (strcmp(line, "CFG.MQTT.CSR") == 0) {
        handleMqttRequest();
    } else if (strncmp(line, "CFG.MQTT.PUT ", 13) == 0) {
        handleMqttInstall(line + 13);
    } else if (strcmp(line, "CFG.MQTT.RESET") == 0) {
        if (!mqtt_request_busy && mqttidentity::reset()) respond("CFG:MQTT.RESET");
        else respondErr("mqtt_identity_reset_failed");
    } else if (strncmp(line, "CFG.PUT ", 8) == 0) {
        handlePut(line + 8);
    } else if (strcmp(line, "CFG.DEL") == 0) {
        handleDel();
    } else if (strcmp(line, "CFG.RAK.INFO") == 0) {
        rak::inspect();
    } else if (strncmp(line, "CFG.RAK.BEGIN ", 14) == 0) {
        handleRakBegin(line + 14);
    } else if (strncmp(line, "CFG.RAK.DATA ", 13) == 0) {
        handleRakData(line + 13);
    } else if (strcmp(line, "CFG.RAK.INSTALL") == 0) {
        rak::install();
    } else if (strcmp(line, "CFG.RAK.ABORT") == 0) {
        rak::abort();
    }
    // Cualquier otra línea (logs ajenos, ruido del monitor) se ignora.
}

}  // namespace

void begin(const Identity& id, const char* (*prepare_samples)(uint8_t proposed_origin)) {
    g_id = id;
    g_prepare_samples = prepare_samples;
    g_line_len = 0;
    g_discard_line = false;
}

void poll() {
    while (Serial.available() > 0) {
        const int c = Serial.read();
        if (c < 0) break;
        if (c == '\r') continue;
        if (c == '\n') {
            if (g_discard_line) {
                g_discard_line = false;
                g_line_len = 0;
                continue;
            }
            g_line[g_line_len] = '\0';
            g_line_len = 0;
            if (strncmp(g_line, "CFG.", 4) == 0) handleLine(g_line);
            mbedtls_platform_zeroize(g_line, sizeof(g_line));
            continue;
        }
        if (g_discard_line) continue;
        if (g_line_len < sizeof(g_line) - 1) {
            g_line[g_line_len++] = static_cast<char>(c);
        } else {
            // Se espera el delimitador antes de interpretar otra orden.
            g_discard_line = true;
        }
    }
}

}  // namespace commission
