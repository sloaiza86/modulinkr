#include "operator_recovery.h"
#include "nbiot.h"
#include "../../shared/diagnostic_log.h"

#include <Arduino.h>
#include <nvs.h>
#include <cstring>

namespace {
constexpr uint32_t kSelectionQuietMs = 121000;
constexpr uint32_t kManualWindowMs = 170000;
constexpr uint32_t kRestoreStartReserveMs = 4000;
constexpr uint32_t kRestoreRetryMs = 30000;
constexpr uint32_t kLearnIntervalMs = 60000;
constexpr char kNamespace[] = "nb-operator";
constexpr char kRecordKey[] = "recovery-v1";

bool validPlmn(const char value[7]) {
    const size_t n = strnlen(value, 7);
    return (n == 5 || n == 6) && strspn(value, "0123456789") == n;
}

bool validDeployment(const uint8_t* deployment) {
    static const uint8_t empty[6]{};
    return deployment && memcmp(deployment, empty, 6) != 0;
}

void report(const char* stage, const char* reason) {
    diag::log("INFO", "node.nbiot", "nbiot.operator_recovery", "stage=%s reason=%s", stage, reason);
}
}

bool OperatorRecovery::load() {
    if (loaded_) return true;
    if (read_failed_ && uint32_t(millis() - last_read_) < kRestoreRetryMs) return false;
    read_failed_ = true;
    last_read_ = millis();
    Record stored{};
    nvs_handle_t handle;
    esp_err_t result = nvs_open(kNamespace, NVS_READONLY, &handle);
    if (result == ESP_OK) {
        size_t length = sizeof(stored);
        result = nvs_get_blob(handle, kRecordKey, &stored, &length);
        nvs_close(handle);
        if (result == ESP_OK && (length != sizeof(stored) || !validPlmn(stored.plmn) ||
                                 !validDeployment(stored.deployment) || stored.phase > Phase::spent)) return false;
    }
    if (result != ESP_OK && result != ESP_ERR_NVS_NOT_FOUND) return false;
    record_ = result == ESP_OK ? stored : Record{};
    loaded_ = true;
    read_failed_ = false;
    return true;
}

bool OperatorRecovery::save(const Record& next) {
    nvs_handle_t handle;
    if (nvs_open(kNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
    const bool ok = nvs_set_blob(handle, kRecordKey, &next, sizeof(next)) == ESP_OK &&
                    nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    if (ok) record_ = next;
    return ok;
}

bool OperatorRecovery::waitBeforeUart() {
    if (startup_) {
        startup_ = false;
        quiet_ = load() && record_.phase == Phase::restoring;
        quiet_start_ = millis();
    }
    // El SIM7028 puede seguir procesando COPS tras un reset independiente del Atom.
    if (quiet_ && uint32_t(millis() - quiet_start_) >= kSelectionQuietMs) quiet_ = false;
    return quiet_;
}

bool OperatorRecovery::restore(Nbiot& modem, bool force) {
    restore_tried_ = true;
    transport_allowed_ = false;
    Nbiot::OperatorStatus status;
    bool already_automatic = !force && modem.operatorStatus(status) && status.mode == 0;
    uint8_t current_sim[16];
    const bool identified = modem.simFingerprint(current_sim);
    if (!identified || memcmp(current_sim, record_.sim, sizeof(current_sim))) {
        // Con otra SIM basta verificar el modo del módem. Su selección manual se conserva.
        if (force) already_automatic = modem.operatorStatus(status) && status.mode == 0;
        if (!already_automatic) {
            transport_allowed_ = identified;
            report("restore", identified ? "different_sim" : "sim_unavailable");
            last_restore_ = millis();
            return transport_allowed_;
        }
    }
    if (!already_automatic) {
        modem.selectOperator(nullptr);
        if (!modem.operatorStatus(status) || status.mode != 0) {
            report("restore", "unverified");
            last_restore_ = millis();
            return false;
        }
    }
    transport_allowed_ = true;
    Record next = record_;
    next.phase = Phase::spent;
    if (!save(next)) {
        report("restore", "record_failed");
        last_restore_ = millis();
        return true;
    }
    restore_tried_ = false;
    report("automatic", "verified");
    return true;
}

bool OperatorRecovery::resume(Nbiot& modem) {
    if (!load() || record_.phase != Phase::restoring) return true;
    if (restore_tried_ && uint32_t(millis() - last_restore_) < kRestoreRetryMs) return transport_allowed_;
    return restore(modem, false);
}

bool OperatorRecovery::onSearchTimeout(Nbiot& modem, const uint8_t deployment[6]) {
    if (!load()) { report("skip", "record_unavailable"); return false; }
    if (!record_.plmn[0]) { report("skip", "no_history"); return false; }
    if (record_.phase != Phase::available) { report("skip", "episode_used"); return false; }
    if (!validDeployment(deployment) || memcmp(deployment, record_.deployment, 6)) {
        report("skip", "scope_mismatch"); return false;
    }
    uint8_t sim[16];
    if (!modem.simFingerprint(sim) || memcmp(sim, record_.sim, sizeof(sim))) {
        report("skip", "sim_unmatched"); return false;
    }
    Nbiot::OperatorStatus status;
    if (!modem.operatorStatus(status) || status.mode != 0 ||
        modem.getCEREG() != Nbiot::CeregStatus::SEARCHING) {
        report("skip", "selection_changed"); return false;
    }

    Record next = record_;
    next.phase = Phase::restoring;
    if (!save(next)) { report("skip", "record_failed"); return false; }
    learned_recently_ = false;
    diag::log("INFO", "node.nbiot", "nbiot.operator_recovery",
              "stage=manual reason=search_timeout plmn=%s", record_.plmn);
    modem.setOperationWindow(kManualWindowMs - kRestoreStartReserveMs);
    const auto result = modem.selectOperator(record_.plmn);
    bool force_restore = result != Nbiot::SelectionResult::ERROR;
    const char* reason = "command_uncertain";
    if (result == Nbiot::SelectionResult::OK) {
        reason = "window_elapsed";
        while (modem.operationTimeLeft(1)) {
            const auto reg = modem.getCEREG();
            if (reg == Nbiot::CeregStatus::REGISTERED_HOME || reg == Nbiot::CeregStatus::REGISTERED_ROAMING) {
                if (!modem.operatorStatus(status)) { reason = "selection_unverified"; break; }
                if (status.mode != 1 || (status.plmn[0] && strcmp(status.plmn, record_.plmn))) {
                    force_restore = status.mode != 0;
                    reason = "selection_changed";
                    break;
                }
                if (!modem.operationTimeLeft(1)) break;
                report("manual", "registered");
                return true;
            }
            if (reg == Nbiot::CeregStatus::REGISTRATION_DENIED) { reason = "denied"; break; }
            delay(modem.operationTimeLeft(5000));
        }
    } else if (result == Nbiot::SelectionResult::ERROR) {
        reason = "command_error";
    }
    modem.setOperationWindow(0);
    report("restore", reason);
    restore(modem, force_restore);
    return false;
}

void OperatorRecovery::finishTransportCheck(Nbiot& modem, bool connected) {
    const bool within_window = modem.operationTimeLeft(1) != 0;
    modem.setOperationWindow(0);
    const char* reason = "window_elapsed";
    if (within_window) reason = connected ? "mqtt_connected" : "mqtt_failed";
    report("restore", reason);
    restore(modem, true);
}

void OperatorRecovery::confirmedDelivery(Nbiot& modem, const uint8_t deployment[6]) {
    if (!validDeployment(deployment) || !load() || record_.phase == Phase::restoring) return;
    const uint32_t now = millis();
    if (learned_recently_ && !memcmp(deployment, last_learn_deployment_, 6) &&
        uint32_t(now - last_learn_) < kLearnIntervalMs) return;
    memcpy(last_learn_deployment_, deployment, 6);
    last_learn_ = now;
    learned_recently_ = true;

    Record next{};
    const auto reg = modem.getCEREG();
    if ((reg != Nbiot::CeregStatus::REGISTERED_HOME && reg != Nbiot::CeregStatus::REGISTERED_ROAMING) ||
        !modem.servingPlmn(next.plmn) || !validPlmn(next.plmn) || !modem.simFingerprint(next.sim)) return;
    memcpy(next.deployment, deployment, 6);
    if (!memcmp(next.plmn, record_.plmn, sizeof(next.plmn)) && !memcmp(next.sim, record_.sim, sizeof(next.sim)) &&
        !memcmp(next.deployment, record_.deployment, sizeof(next.deployment)) && record_.phase == Phase::available) return;
    if (!save(next)) { report("learn", "record_failed"); return; }
    diag::log("INFO", "node.nbiot", "nbiot.operator_learned",
              "reason=confirmed_delivery plmn=%s", next.plmn);
}
