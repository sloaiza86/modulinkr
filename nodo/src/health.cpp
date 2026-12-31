// ModuLinkr, registro de salud del nodo en LittleFS (implementación)

#include "health.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <LittleFS.h>
#include <esp_system.h>
#if defined(ARDUINO_ARCH_ESP32)
#include <cerrno>
#include <sys/stat.h>
#endif

namespace health {

namespace {
constexpr const char* kPath    = "/health.json";
constexpr const char* kTmpPath = "/health.tmp";

bool writable = false;

bool recordMissing() {
#if defined(ARDUINO_ARCH_ESP32)
    struct stat info;
    return stat("/littlefs/health.json", &info) != 0 && errno == ENOENT;
#else
    return !LittleFS.exists(kPath);
#endif
}
}  // namespace

bool load(Record& out) {
    writable = false;
    File f = LittleFS.open(kPath, "r");
    if (!f) {
        if (!recordMissing()) return false;
        out = Record{};
        writable = true;
        return true;
    }

    JsonDocument doc;
    const DeserializationError err = deserializeJson(doc, f);
    f.close();
    if (err || !doc["boots"].is<uint32_t>() || !doc["maintenance_id"].is<uint32_t>()) return false;

    out.maintenance_id = doc["maintenance_id"] | 0u;
    out.maintenance_action = doc["maintenance_action"] | 0u;
    out.maintenance_pending = doc["maintenance_pending"] | false;
    out.counters_since = doc["counters_since"] | 0u;
    out.boots            = doc["boots"]            | 0u;
    out.reset_reason     = doc["reset_reason"]     | 0u;
    out.probes           = doc["probes"]           | 0u;
    out.reinits          = doc["reinits"]          | 0u;
    out.resets           = doc["resets"]           | 0u;
    out.reboots          = doc["reboots"]          | 0u;
    out.last_event_epoch = doc["last_event_epoch"] | 0u;
    out.last_fault       = doc["last_fault"]       | 0u;
    out.tx_psend         = doc["tx_psend"]         | 0u;
    out.tx_done          = doc["tx_done"]          | 0u;
    out.rx_valid         = doc["rx_valid"]         | 0u;
    out.cfg_rollbacks    = doc["cfg_rollbacks"]    | 0u;
    out.fw_installs      = doc["fw_installs"]      | 0u;
    out.fw_confirms      = doc["fw_confirms"]      | 0u;
    out.fw_rollbacks     = doc["fw_rollbacks"]     | 0u;
    const JsonVariantConst recovery = doc["radio_recovery"];
    out.radio_recovery.attempted_at = recovery["attempted_at"] | 0u;
    out.radio_recovery.verified_at = recovery["verified_at"] | 0u;
    out.radio_recovery.cause = static_cast<RecoveryCause>(recovery["cause"] | uint8_t(0));
    out.radio_recovery.reset = static_cast<ResetOutcome>(recovery["reset"] | uint8_t(0));
    const JsonVariantConst observations = doc["radio_observations"];
    out.radio_observations.boots = observations["boots"] | 0u;
    out.radio_observations.boots_since = observations["boots_since"] | 0u;
    out.radio_observations.link_recovered_at = observations["link_recovered_at"] | 0u;
    out.radio_observations.link_recovery_pending = observations["link_recovery_pending"] | false;
    writable = true;
    return true;
}

bool available() { return writable; }

bool save(const Record& r) {
    if (!writable) return false;
    JsonDocument doc;
    doc["maintenance_id"] = r.maintenance_id;
    doc["maintenance_action"] = r.maintenance_action;
    doc["maintenance_pending"] = r.maintenance_pending;
    doc["counters_since"] = r.counters_since;
    doc["boots"]            = r.boots;
    doc["reset_reason"]     = r.reset_reason;
    doc["probes"]           = r.probes;
    doc["reinits"]          = r.reinits;
    doc["resets"]           = r.resets;
    doc["reboots"]          = r.reboots;
    doc["last_event_epoch"] = r.last_event_epoch;
    doc["last_fault"]       = r.last_fault;
    doc["tx_psend"]         = r.tx_psend;
    doc["tx_done"]          = r.tx_done;
    doc["rx_valid"]         = r.rx_valid;
    doc["cfg_rollbacks"]    = r.cfg_rollbacks;
    doc["fw_installs"]      = r.fw_installs;
    doc["fw_confirms"]      = r.fw_confirms;
    doc["fw_rollbacks"]     = r.fw_rollbacks;
    if (r.radio_recovery.reset != ResetOutcome::None) {
        JsonObject recovery = doc["radio_recovery"].to<JsonObject>();
        recovery["attempted_at"] = r.radio_recovery.attempted_at;
        recovery["verified_at"] = r.radio_recovery.verified_at;
        recovery["cause"] = static_cast<uint8_t>(r.radio_recovery.cause);
        recovery["reset"] = static_cast<uint8_t>(r.radio_recovery.reset);
    }
    JsonObject observations = doc["radio_observations"].to<JsonObject>();
    observations["boots"] = r.radio_observations.boots;
    observations["boots_since"] = r.radio_observations.boots_since;
    observations["link_recovered_at"] = r.radio_observations.link_recovered_at;
    observations["link_recovery_pending"] = r.radio_observations.link_recovery_pending;

    if (doc.overflowed()) return false;
    File f = LittleFS.open(kTmpPath, "w");
    if (!f) return false;
    const size_t written = serializeJson(doc, f);
    f.close();
    if (written != measureJson(doc)) {
        LittleFS.remove(kTmpPath);
        return false;
    }

    // Se comprueba el archivo cerrado antes de sustituir la última copia válida.
    File stored = LittleFS.open(kTmpPath, "r");
    if (!stored) return false;
    JsonDocument check;
    const bool complete = stored.size() == written && !deserializeJson(check, stored) &&
                          check.as<JsonVariantConst>() == doc.as<JsonVariantConst>();
    stored.close();
    return complete && LittleFS.rename(kTmpPath, kPath);
}

const char* resetReasonName(uint8_t reason) {
    switch (static_cast<esp_reset_reason_t>(reason)) {
        case ESP_RST_POWERON:  return "power_on";
        case ESP_RST_EXT:      return "external_reset";
        case ESP_RST_SW:       return "software";
        case ESP_RST_PANIC:    return "panic";
        case ESP_RST_INT_WDT:  return "interrupt_watchdog";
        case ESP_RST_TASK_WDT: return "task_watchdog";
        case ESP_RST_WDT:      return "watchdog";
        case ESP_RST_BROWNOUT: return "brownout";
        case ESP_RST_SDIO:     return "sdio";
        case ESP_RST_DEEPSLEEP:return "deep sleep";
        default:               return "unknown";
    }
}

}  // namespace health
