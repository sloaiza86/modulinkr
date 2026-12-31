#include "replacement_radio.h"
// ModuLinkr, driver LoRa P2P (implementación)

#include "lora.h"
#include "lora_region.h"
#include "rak_version.h"
#include "route_trace.h"

#include <Arduino.h>
#include <algorithm>
#include <cstring>
#include <cstdlib>
#include <esp_random.h>

#include "nodeclock.h"
#include "../../shared/diagnostic_log.h"

namespace {

constexpr uint16_t kPreambleSymbols = 8;  // valor estándar para LoRaWAN/P2P

bool sameRecoveryScope(const gateway_recovery_radio::Invitation& left, const gateway_recovery_radio::Invitation& right) {
    return left.operation == right.operation && left.deployment == right.deployment && left.previous == right.previous
        && left.replacement == right.replacement && left.generation == right.generation;
}

// Convierte dos caracteres hex en un byte. Devuelve -1 si no son hex.
int hexPair(char hi, char lo) {
    auto nib = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        return -1;
    };
    const int h = nib(hi);
    const int l = nib(lo);
    if (h < 0 || l < 0) return -1;
    return (h << 4) | l;
}

}  // namespace

bool LoraP2P::begin(HardwareSerial& uart,
                    int8_t rx_pin,
                    int8_t tx_pin,
                    const char* region,
                    unsigned long freq_hz,
                    uint8_t sf,
                    uint16_t bw_khz,
                    uint8_t cr_index,
                    uint8_t tx_power_dbm,
                    uint8_t network_id,
                    uint8_t node_id,
                    uint8_t ttl) {
    initialized_ = false;
    strncpy(fw_version_, "no response", sizeof(fw_version_) - 1);
    fw_version_[sizeof(fw_version_) - 1] = '\0';
    if (!lora_region::containsChannel(region, freq_hz, bw_khz) ||
        sf < 7 || sf > 12 || tx_power_dbm < 2 || tx_power_dbm > 22) {
        uart_ = nullptr;
        diag::log("ERROR", "node.radio", "radio.init_failed", "stage=profile");
        return false;
    }
    uart_        = &uart;
    rx_pin_      = rx_pin;
    tx_pin_      = tx_pin;
    freq_hz_     = freq_hz;
    tx_dbm_      = tx_power_dbm;
    network_id_  = network_id;
    node_id_     = node_id;
    ttl_         = ttl;
    sf_          = sf;
    bw_khz_      = bw_khz;
    cr_index_    = cr_index;

    if (!applyRadioConfig()) return false;

    clearFaults();
    discardTxQueue();

    initialized_ = true;
    return true;
}

bool LoraP2P::radioCommand(const char* stage, const char* command, uint32_t timeout_ms, bool required) {
    if (uart_ == nullptr) return false;
    // Se espera silencio entre respuestas: cortar a los 512 bytes podía
    // dejar el final de una recepción mezclado con la respuesta del comando.
    const uint32_t drain_start = millis();
    uint32_t quiet_start = drain_start;
    if (!reset_banner_pending_) {
        line_len_ = 0;
        line_discard_ = false;
    }
    while (millis() - drain_start < 200 && millis() - quiet_start < 20) {
        while (uart_->available() > 0 && millis() - drain_start < 200) {
            observeDiscardedByte(static_cast<char>(uart_->read()), stage);
            quiet_start = millis();
        }
        delay(1);
    }
    line_len_ = 0;
    line_discard_ = false;
    if (millis() - quiet_start < 20) {
        diag::log("WARNING", "node.radio", "radio.init_failed", "stage=%s reason=uart_not_quiet", stage);
        return false;
    }
    if (strcmp(command, "AT+NWM=?") == 0) work_mode_ = -1;
    diag::log("DEBUG", "node.radio", "radio.init_command", "stage=%s command=%s timeout_ms=%lu",
              stage, command, static_cast<unsigned long>(timeout_ms));
    // La recuperación espacia bytes para activar el cierre de recepción
    // UART del RUI antiguo; la operación normal conserva la escritura rápida.
    if (strcmp(stage, "probe_paced") == 0 || strcmp(stage, "wake_paced") == 0) {
        for (const char* p = command; *p; ++p) {
            char symbol[2] = {*p, '\0'};
            uart_->print(symbol);
            uart_->flush();
            delay(2);
        }
    } else uart_->print(command);
    uart_->print("\r\n");
    const bool reset_command = strcmp(command, "ATZ") == 0;
    if (reset_command) {
        reset_attempted_ = true;
        last_reset_ms_ = millis();
        reset_outcome_ = health::ResetOutcome::Sent;
        reset_banner_pending_ = true;
        diag::log("INFO", "node.radio", "radio.reset_sent", "command=ATZ cooldown_ms=300000");
    }
    if (strcmp(command, "AT") == 0) probe_attempted_ = true;
    char line[192] = {};
    size_t length = 0;
    bool truncated = false;
    const uint32_t start = millis();
    while (millis() - start < timeout_ms) {
        while (uart_->available() > 0 && millis() - start < timeout_ms) {
            const char c = static_cast<char>(uart_->read());
            if (c == '\r') continue;
            if (c != '\n') {
                if (length < sizeof(line) - 1) line[length++] = c;
                else truncated = true;
                continue;
            }
            line[length] = '\0';
            if (length) {
                // Los eventos de recepción no son respuestas al comando.
                if (strncmp(line, "+EVT:", 5) != 0) {
                    diag::log("DEBUG", "node.radio", "radio.init_response", "stage=%s response=%s truncated=%s",
                              stage, line, truncated ? "true" : "false");
                    if (!truncated && strcmp(command, "AT+NWM=?") == 0 &&
                        strlen(line) == 8 && strncmp(line, "AT+NWM=", 7) == 0 &&
                        line[7] >= '0' && line[7] <= '2') work_mode_ = line[7] - '0';
                    // ATZ puede responder con el banner en vez de OK. La
                    // disponibilidad se comprueba con otro AT tras la espera.
                    if (!truncated && observeBootBanner(line, stage) && reset_command) return true;
                    if (!truncated && strcmp(line, "OK") == 0) return true;
                    if (strstr(line, "ERROR") != nullptr || strcmp(line, "AT_COMMAND_NOT_FOUND") == 0 ||
                        strcmp(line, "COMMAND_LOCKED") == 0) {
                        diag::log(required ? "ERROR" : "WARNING", "node.radio", "radio.init_failed",
                                  "stage=%s command=%s reason=rejected response=%s", stage, command, line);
                        return false;
                    }
                }
                length = 0;
                truncated = false;
            }
        }
        delay(1);
    }
    line[length] = '\0';
    diag::log(required ? "ERROR" : "WARNING", "node.radio", "radio.init_failed",
              "stage=%s command=%s reason=timeout elapsed_ms=%lu partial=%s truncated=%s",
              stage, command, static_cast<unsigned long>(millis() - start),
              length ? line : "none", truncated ? "true" : "false");
    return false;
}

bool LoraP2P::observeBootBanner(const char* line, const char* stage) {
    constexpr char banner[] = "RAKwireless RAK3172";
    constexpr size_t length = sizeof(banner) - 1;
    if (std::strncmp(line, banner, length) != 0 ||
        (line[length] != '\0' && line[length] != '-' && line[length] != ' ')) return false;

    const bool commanded = reset_banner_pending_;
    if (!commanded && !configured_once_) return true;
    const uint32_t now = millis();
    if (commanded) {
        reset_banner_pending_ = false;
        reset_outcome_ = health::ResetOutcome::BootObserved;
    } else if (observed_radio_boots_ && now - last_boot_banner_ms_ < kResetSettleMs) {
        return true;
    }
    last_boot_banner_ms_ = now;
    ++observed_radio_boots_;
    diag::log("INFO", "node.radio", "radio.reset_observed", "stage=%s evidence=boot_banner commanded=%s",
              stage, commanded ? "true" : "false");
    return true;
}

void LoraP2P::observeDiscardedByte(char byte, const char* stage) {
    if (byte == '\r' || byte == '\n') {
        if (line_len_ && !line_discard_) {
            line_[line_len_] = '\0';
            observeBootBanner(line_, stage);
        }
        line_len_ = 0;
        line_discard_ = false;
    } else if (line_len_ < kLineMax - 1 && !line_discard_) {
        line_[line_len_++] = byte;
    } else {
        line_discard_ = true;
    }
}

bool LoraP2P::applyRadioConfig() {
    probe_attempted_ = false;
    probe_ok_ = false;
    if (uart_ == nullptr) return false;
    // El buffer predeterminado de 256 bytes no contiene una recepción de
    // hasta 242 bytes codificada en hexadecimal y su cabecera de evento.
    uart_->flush();
    uart_->end();
    if (uart_->setRxBufferSize(4096) != 4096) return false;
    uart_->begin(115200, SERIAL_8N1, rx_pin_, tx_pin_);
    line_len_ = 0;
    line_discard_ = false;
    cad_ok_ = false;
    probe_ok_ = synchronizeModule();
    if (!probe_ok_ && !softReset()) return false;
    queryVersion();
    const auto firmware_state = rakversion::classify(fw_version_);
    if (firmware_state != rakversion::State::APPROVED) {
        diag::log("ERROR", "node.radio", "radio.firmware_unapproved", "version=%s state=%s onboarding_required=true",
                  fw_version_, rakversion::stateName(firmware_state));
        return false;
    }
    if (!radioCommand("mode_query", "AT+NWM=?", 1500) || work_mode_ < 0) return false;
    if (work_mode_ != 0) {
        if (!radioCommand("p2p_mode", "AT+NWM=0", 1500)) return false;
        delay(kResetSettleMs);
        if (!synchronizeModule() || !radioCommand("mode_verify", "AT+NWM=?", 1500) || work_mode_ != 0) return false;
    }
    if (!stopReception("stop_receive")) return false;
    // El host controla la radio por UART también entre transmisiones.
    // Se evita el sueño automático del coprocesador en esta interfaz.
    if (!radioCommand("uart_awake", "AT+LPM=0", 1500)) return false;
    char command[96];
    snprintf(command, sizeof(command), "AT+P2P=%lu:%u:%u:%u:%u:%u",
             freq_hz_, sf_, bw_khz_, cr_index_, kPreambleSymbols, tx_dbm_);
    if (!radioCommand("parameters", command, 1500)) return false;
    cad_ok_ = radioCommand("cad", "AT+CAD=1", 1500, false);
    if (!radioCommand("receive", "AT+PRECV=65533", 1500)) return false;
    configured_once_ = true;
    return true;
}

bool LoraP2P::synchronizeModule() {
    if (uart_ == nullptr) return false;
    // CRLF termina un comando cortado por Upload o ESP.restart y permite
    // despertar el módulo antes de enviar el primer comando completo.
    for (unsigned attempt = 0; attempt < 2; ++attempt) {
        uart_->print("\r\n");
        uart_->flush();
        delay(100);
        if (radioCommand(attempt ? "probe_retry" : "probe", "AT", 1500, false)) return true;
    }
    // Se intenta detener RX incluso si el sondeo no obtuvo respuesta.
    if (stopReception("sync_stop_receive") && radioCommand("sync_probe", "AT", 1500, false)) return true;
    diag::log("WARNING", "node.radio", "radio.uart_recovery", "action=paced_probe interbyte_ms=2");
    if (!radioCommand("probe_paced", "AT", 1500, false)) return false;
    return radioCommand("wake_paced", "AT+LPM=0", 1500, false);
}

bool LoraP2P::stopReception(const char* stage) {
    for (unsigned attempt = 0; attempt < 3; ++attempt) {
        if (radioCommand(stage, "AT+PRECV=0", 1500, false)) return true;
        if (attempt < 2) delay(300);
    }
    return false;
}

bool LoraP2P::softReset() {
    reset_outcome_ = health::ResetOutcome::NotSent;
    if (uart_ == nullptr) return false;
    // Evita encadenar ATZ cada 30 s contra un módulo que no confirma el reset.
    if (reset_attempted_ && millis() - last_reset_ms_ < 300000) {
        reset_outcome_ = health::ResetOutcome::Deferred;
        diag::log("WARNING", "node.radio", "radio.reset_deferred", "retry_ms=300000");
        return false;
    }
    diag::log("WARNING", "node.radio", "radio.startup_recovery", "action=ATZ reason=uart_unresponsive_or_recovery");
    radioCommand("reset", "ATZ", 1500, false);
    // El banner puede llegar tras un OK. Se escucha durante el margen de
    // arranque ya reservado, sin enviar otras órdenes al módulo.
    const uint32_t settle_start = millis();
    while (millis() - settle_start < kResetSettleMs) {
        while (uart_->available() > 0 && millis() - settle_start < kResetSettleMs) {
            observeDiscardedByte(static_cast<char>(uart_->read()), "reset_settle");
        }
        delay(1);
    }
    probe_ok_ = synchronizeModule();
    reset_banner_pending_ = false;
    return probe_ok_;
}

void LoraP2P::clearFaults() {
    // Base temporal de los dos detectores: sin fijarla, el criterio de
    // silencio compararía contra un último evento en el instante 0 y
    // dispararía en falso durante el primer ciclo.
    const uint32_t now = millis();
    tx_uncertain_ = false;

    last_done_ms_  = now;
    last_psend_ms_ = now;
    psend_no_done_ = 0;
    mute_flagged_  = false;

    last_rx_ms_       = now;
    psend_at_last_rx_ = tx_psend_;
    rx_silent_        = false;
}

void LoraP2P::discardTxQueue() {
    clearDirectRegisterBackoff();
    registerParentProgress.invalidate();
    // Las tramas encoladas no sobreviven a una reinicialización de la radio:
    // se contabilizan en vez de desaparecer sin rastro.
    if (tx_in_flight_) notifyTxResult(last_tx_, last_tx_len_, last_sample_ts_, false);
    for (size_t i = 0; i < txq_count_; ++i) {
        const auto& slot = txq_[(txq_head_ + i) % kTxQueue];
        notifyTxResult(slot.buf, slot.len, slot.sample_ts, false);
    }
    tx_dropped_   += txQueued();
    relay_echo_len_ = 0;
    relay_register_.len = 0;
    relay_register_.in_flight = false;
    root_echo_in_flight_ = false;
    relay_sample_.len = 0;
    relay_priority_tx_ = false;
    relay_ack_len_ = 0;
    txq_head_      = 0;
    txq_count_     = 0;
    rx_rearm_      = RxRearm::Idle;
    tx_in_flight_  = false;
    busy_at_ms_    = 0;
    busy_retry_pending_ = false;
    relay_listen_ms_ = 0;
    busy_tries_    = 0;
    last_tx_len_   = 0;
    last_relay_sample_sent_ = false;
    raw_listening_ = false;
    ack_guard_active_ = false;
    last_sample_ts_ = 0;
    hold_until_ms_ = 0;
    line_len_      = 0;
    line_discard_  = false;
}

bool LoraP2P::reinitRadio() {
    initialized_ = false;
    discardTxQueue();

    if (!applyRadioConfig()) return false;

    clearFaults();
    initialized_ = true;
    return true;
}

bool LoraP2P::resetModule() {
    initialized_ = false;
    probe_attempted_ = false;
    probe_ok_ = false;
    discardTxQueue();
    if (!softReset()) return false;
    const auto outcome = reset_outcome_;
    const bool ready = reinitRadio();
    if (outcome == health::ResetOutcome::Sent || outcome == health::ResetOutcome::BootObserved) {
        reset_outcome_ = outcome;
    }
    return ready;
}

bool LoraP2P::prepareForRestart() {
    initialized_ = false;
    // Se deja terminar el envío físico antes de emitir órdenes de control.
    // No se procesa otra petición recibida durante la preparación OTA.
    if (tx_in_flight_) {
        const uint32_t elapsed = millis() - in_flight_at_ms_;
        if (elapsed < in_flight_guard_ms_) delay(in_flight_guard_ms_ - elapsed);
    }
    discardTxQueue();
    if (uart_ == nullptr) return false;
    if (!stopReception("restart_idle")) return false;
    if (!radioCommand("restart_probe", "AT", 1500, false)) return false;
    uart_->flush();
    return true;
}

void LoraP2P::queryVersion() {
    strncpy(fw_version_, "no response", sizeof(fw_version_) - 1);
    fw_version_[sizeof(fw_version_) - 1] = '\0';
    if (uart_ == nullptr) return;

    radioCommand("version_probe", "AT", 1500, false);

    diag::log("DEBUG", "node.radio", "radio.init_command", "stage=version command=AT+VER=? timeout_ms=1500");
    uart_->print("AT+VER=?\r\n");

    // Acumula la respuesta CRUDA durante una ventana amplia (el timeout de
    // la librería es de solo 200 ms; damos margen de sobra al módulo).
    char   raw[160];
    size_t rlen = 0;
    const uint32_t t0 = millis();
    while (millis() - t0 < 1500) {
        while (uart_->available() > 0 && millis() - t0 < 1500) {
            const char c = static_cast<char>(uart_->read());
            if (rlen < sizeof(raw) - 1) raw[rlen++] = c;
        }
        delay(1);
    }
    raw[rlen] = '\0';
    diag::log("DEBUG", "node.radio", "radio.init_response", "stage=version response=%s truncated=%s",
              rlen ? raw : "none", rlen == sizeof(raw) - 1 ? "true" : "false");
    if (rlen == 0) return;  // módulo mudo: queda "sin respuesta"

    // RUI3 responde a la consulta con la forma "AT+VER=<valor>" (p. ej.
    // "AT+VER=RUI_4.0.6_RAK3172-E"). Extrae lo que sigue al primer '=' que
    // no sea el eco del propio comando ("AT+VER=?"), hasta el fin de línea.
    for (const char* q = raw; *q != '\0'; ++q) {
        if (*q == '=' && q[1] != '?' && q[1] != '\0') {
            size_t k = 0;
            for (const char* v = q + 1;
                 *v != '\0' && *v != '\r' && *v != '\n' && k < sizeof(fw_version_) - 1;
                 ++v) {
                fw_version_[k++] = *v;
            }
            fw_version_[k] = '\0';
            if (k > 0) return;
        }
    }

    // Sin '=' util: recorre la respuesta línea a línea (sin destruir raw) y
    // toma la primera que no sea el eco del comando ni el "OK".
    const char* p = raw;
    while (*p != '\0') {
        while (*p == '\r' || *p == '\n') ++p;   // salta separadores
        if (*p == '\0') break;
        const char* start = p;
        while (*p != '\0' && *p != '\r' && *p != '\n') ++p;
        const size_t n = static_cast<size_t>(p - start);
        char line[64];
        const size_t m = n < sizeof(line) - 1 ? n : sizeof(line) - 1;
        std::memcpy(line, start, m);
        line[m] = '\0';
        if (strstr(line, "AT+VER") == nullptr && strcmp(line, "OK") != 0) {
            strncpy(fw_version_, line, sizeof(fw_version_) - 1);
            fw_version_[sizeof(fw_version_) - 1] = '\0';
            return;
        }
    }

    // Solo llegó eco y/o OK: guarda el crudo compactado (separadores a '|')
    // para poder diagnosticar qué respondió exactamente el módulo.
    size_t j = 0;
    for (size_t i = 0; i < rlen && j < sizeof(fw_version_) - 1; ++i) {
        const char c = raw[i];
        fw_version_[j++] = (c == '\r' || c == '\n') ? '|' : c;
    }
    fw_version_[j] = '\0';
}

// ----- Seguridad de la interfaz aire (v2.2, frame-format.md §14) -----

void LoraP2P::setSecurity(bool enabled, const uint8_t key[protocol::kKeyBytes]) {
    clearDirectRegisterBackoff();
    registerParentProgress.invalidate();
    if (ccm_ready_) {
        mbedtls_ccm_free(&ccm_);
        ccm_ready_ = false;
    }
    sec_enabled_ = false;
    if (!enabled) return;
    if (key == nullptr) { initialized_=false; return; }

    std::memcpy(sec_key_, key, protocol::kKeyBytes);
    mbedtls_ccm_init(&ccm_);
    if (mbedtls_ccm_setkey(&ccm_, MBEDTLS_CIPHER_ID_AES, sec_key_,
                           protocol::kKeyBytes * 8) != 0) {
        // Fallo del setkey (no debería ocurrir con AES-128): mejor operar
        // en claro y que se note en banco (las tramas no validarán en el
        // gateway) que operar con un contexto roto.
        mbedtls_ccm_free(&ccm_);
        initialized_=false;
        return;
    }
    ccm_ready_  = true;
    sec_enabled_ = true;
}

uint32_t LoraP2P::ownSecTs(uint16_t seq) {
    // Con hora: epoch de esta transmisión. El sec_ts es del SOBRE, no del
    // dato: un reintento reconstruye la trama y lo refresca (nonce nuevo,
    // spec §14.2); el ts de captura del payload es el inmutable.
    if (nodeclock::synced()) {
        const uint32_t now = nodeclock::epochNow();
        if (now >= protocol::kSecSaltMax) return now;
        // Reloj sincronizado a una época implausible: cae al salt.
    }

    // Sin hora: salt de sesión en [1, kSecSaltMax), spec §14.4. Se genera
    // perezosamente y se regenera si el seq propio envuelve sin haber
    // sincronizado nunca (evita reutilizar nonce tras 65536 tramas).
    if (sec_salt_ == 0) {
        sec_salt_ = (esp_random() % (protocol::kSecSaltMax - 1)) + 1;
    }
    if (seq != 0) {  // seq 0 es el NODE_REGISTER, fijo: no mide el avance
        if (sec_seq_seen_ && protocol::seqOlder(seq, sec_last_seq_)) {
            sec_salt_ = (esp_random() % (protocol::kSecSaltMax - 1)) + 1;
        }
        sec_last_seq_ = seq;
        sec_seq_seen_ = true;
    }
    return sec_salt_;
}

void LoraP2P::buildNonce(uint8_t nonce[protocol::kNonceBytes],
                         const uint8_t* hdr, uint32_t sec_ts) {
    using namespace protocol;
    // Cada salto usa la identidad, el arranque y el contador del transmisor.
    (void)sec_ts;
    std::memcpy(nonce,hdr+kOffTxUid,6);
    std::memcpy(nonce+6,hdr+kOffTxBoot,4);
    std::memcpy(nonce+10,hdr+kOffTxCounter,3);
}

void LoraP2P::buildAad(uint8_t aad[protocol::kHeaderBytes + protocol::kSecTsBytes],
                       const uint8_t* hdr, uint32_t sec_ts) {
    using namespace protocol;
    // Se autentican la cabecera y la marca de tiempo de cada salto.
    std::memcpy(aad, hdr, kHeaderBytes);
    std::memcpy(&aad[kHeaderBytes], &sec_ts, sizeof(sec_ts));
}

// La transmisión directa y la entrega en custodia conservan la misma
// marca de tiempo, los valores y sus estados. La ruta se añade después.
static size_t encodeTelemetry(uint8_t* payload, uint32_t ts, const float* values,
                              const uint8_t* states, uint8_t count) {
    if (!count || count > LoraP2P::kMaxValues || !values || !states) return 0;
    const size_t value_bytes = sizeof(float) * count;
    std::memcpy(payload, &ts, sizeof(ts));
    std::memcpy(payload + sizeof(ts), values, value_bytes);
    std::memcpy(payload + sizeof(ts) + value_bytes, states, count);
    return sizeof(ts) + value_bytes + count;
}

LoraP2P::Status LoraP2P::sendTelemetry(uint16_t seq,
                                       uint32_t ts,
                                       const float* values,
                                       const uint8_t* st,
                                       uint8_t n_values,
                                       uint8_t hop_dst) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    uint8_t payload[4u + 5u * kMaxValues];
    const size_t payload_len = encodeTelemetry(payload, ts, values, st, n_values);
    if (!payload_len) return Status::INVALID_ARGS;

    uint8_t routed[80];
    const size_t len = routing::pack(routed, payload, payload_len, &node_id_, 1);
    return sendRoute(hop_dst, protocol::kAddrGateway, seq, protocol::kFrameTelemetryRoute,
                     routed, static_cast<uint8_t>(len));
}

LoraP2P::Status LoraP2P::sendModbusDebug(uint16_t seq, uint8_t dev_index,
                                         uint8_t status,
                                         const uint8_t* req, uint8_t req_len,
                                         const uint8_t* resp, uint8_t resp_len,
                                         const uint8_t* purged, uint8_t purged_len,
                                         uint32_t purged_total, uint32_t resync_total,
                                         uint8_t hop_dst) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    const size_t total = 5u + req_len + resp_len + purged_len + 8u;
    if (req == nullptr || req_len == 0 ||
        (resp == nullptr && resp_len > 0) ||
        (purged == nullptr && purged_len > 0) ||
        total > protocol::kMaxPayload) {
        return Status::INVALID_ARGS;
    }

    // Payload MODBUS_DEBUG v3.4 (spec §15.1):
    //   dev_index + status + req_len + resp_len + purge_len
    //   + req + resp + purged + purged_total + resync_total
    uint8_t payload[protocol::kMaxPayload];
    payload[0] = dev_index;
    payload[1] = status;
    payload[2] = req_len;
    payload[3] = resp_len;
    payload[4] = purged_len;
    size_t off = 5;
    std::memcpy(&payload[off], req, req_len);          off += req_len;
    if (resp_len > 0)   { std::memcpy(&payload[off], resp, resp_len);     off += resp_len; }
    if (purged_len > 0) { std::memcpy(&payload[off], purged, purged_len); off += purged_len; }
    std::memcpy(&payload[off], &purged_total, sizeof(purged_total)); off += sizeof(purged_total);
    std::memcpy(&payload[off], &resync_total, sizeof(resync_total)); off += sizeof(resync_total);

    return buildAndSend(hop_dst,
                        node_id_,
                        protocol::kAddrGateway,
                        seq,
                        protocol::kFrameModbusDebug,
                        ttl_,
                        payload,
                        static_cast<uint8_t>(off));
}

LoraP2P::Status LoraP2P::sendConfigAck(uint16_t seq, uint8_t hop_dst,
                                       uint32_t xfer_id, uint8_t frag_total,
                                       uint32_t mask) {
    if (!initialized_) return Status::NOT_INITIALIZED;

    // Payload v3.5 (spec §17.2), 9 bytes: xfer_id, total y mapa de recibidos.
    uint8_t payload[9];
    std::memcpy(&payload[0], &xfer_id, sizeof(xfer_id));
    payload[4] = frag_total;
    std::memcpy(&payload[5], &mask, sizeof(mask));

    return buildAndSend(hop_dst, node_id_, protocol::kAddrGateway, seq,
                        protocol::kFrameConfigAck, ttl_,
                        payload, sizeof(payload));
}

LoraP2P::Status LoraP2P::sendConfigData(uint16_t seq, uint8_t hop_dst,
                                        uint32_t req_id, uint8_t frag_idx,
                                        uint8_t frag_total, uint16_t offset,
                                        const uint8_t* data, uint8_t len) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    if (data == nullptr || len == 0) return Status::INVALID_ARGS;
    if (static_cast<size_t>(8 + len) > protocol::kMaxPayload) {
        return Status::INVALID_ARGS;
    }

    // Payload v3.6 (spec §17.7), idéntico en forma al CONFIG_PUSH: quien lo
    // reensambla usa el mismo código en los dos sentidos.
    uint8_t payload[8 + 213];
    std::memcpy(&payload[0], &req_id, sizeof(req_id));
    payload[4] = frag_idx;
    payload[5] = frag_total;
    std::memcpy(&payload[6], &offset, sizeof(offset));
    std::memcpy(&payload[8], data, len);

    return buildAndSend(hop_dst, node_id_, protocol::kAddrGateway, seq,
                        protocol::kFrameConfigData, ttl_,
                        payload, static_cast<uint8_t>(8 + len));
}

LoraP2P::Status LoraP2P::sendConfigResult(uint16_t seq, uint8_t hop_dst,
                                          uint32_t xfer_id, uint8_t status,
                                          const char* detail) {
    if (!initialized_) return Status::NOT_INITIALIZED;

    // Payload v3.5 (spec §17.4): xfer_id, status y un texto opcional con el
    // motivo, sin terminador (la longitud la da payload_length).
    constexpr size_t kDetailMax = 64;
    uint8_t payload[5 + kDetailMax];
    std::memcpy(&payload[0], &xfer_id, sizeof(xfer_id));
    payload[4] = status;

    size_t n = 0;
    if (detail != nullptr) {
        n = strnlen(detail, kDetailMax);
        std::memcpy(&payload[5], detail, n);
    }

    return buildAndSend(hop_dst, node_id_, protocol::kAddrGateway, seq,
                        protocol::kFrameConfigResult, ttl_,
                        payload, static_cast<uint8_t>(5 + n));
}

LoraP2P::Status LoraP2P::sendFwStatus(uint16_t seq, uint8_t hop_dst,
                                      uint32_t xfer_id, uint32_t written,
                                      uint8_t state) {
    if (!initialized_) return Status::NOT_INITIALIZED;

    // Payload v3.7 (spec §18.3), 9 bytes: xfer_id, bytes escritos y estado.
    // El contador es de 32 bits y no de 16 como el desplazamiento del canal de
    // configuración, porque una imagen de 508 kB no cabe en 16.
    uint8_t payload[9];
    std::memcpy(&payload[0], &xfer_id, sizeof(xfer_id));
    std::memcpy(&payload[4], &written, sizeof(written));
    payload[8] = state;

    return buildAndSend(hop_dst, node_id_, protocol::kAddrGateway, seq,
                        protocol::kFrameFwStatus, ttl_,
                        payload, sizeof(payload));
}

LoraP2P::Status LoraP2P::sendFwBcastMap(uint16_t seq, uint8_t hop_dst,
                                        uint32_t xfer_id, uint8_t part,
                                        uint8_t parts, const uint8_t* bits,
                                        size_t len) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    if (len > protocol::kMaxPayloadSecure - 6) return Status::INVALID_ARGS;

    // Payload v4.0 (spec §20.9), 6 bytes de cabecera y el trozo del mapa.
    uint8_t payload[protocol::kMaxPayloadSecure];
    std::memcpy(&payload[0], &xfer_id, sizeof(xfer_id));
    payload[4] = part;
    payload[5] = parts;
    std::memcpy(&payload[6], bits, len);

    return buildAndSend(hop_dst, node_id_, protocol::kAddrGateway, seq,
                        protocol::kFrameFwBcastMap, ttl_,
                        payload, 6 + len);
}

LoraP2P::Status LoraP2P::sendNodePong(uint16_t seq, uint8_t hop_dst,
                                      uint16_t req_id, uint8_t verdict,
                                      uint8_t reason) {
    if (!initialized_) return Status::NOT_INITIALIZED;

    // Payload v4.1 (spec §22.2): la petición que se contesta, el veredicto y,
    // si es que no, por qué.
    uint8_t payload[4];
    std::memcpy(&payload[0], &req_id, sizeof(req_id));
    payload[2] = verdict;
    payload[3] = reason;

    return buildAndSend(hop_dst, node_id_, protocol::kAddrGateway, seq,
                        protocol::kFrameNodePong, ttl_,
                        payload, sizeof(payload));
}

LoraP2P::Status LoraP2P::sendFwResult(uint16_t seq, uint8_t hop_dst,
                                      uint32_t xfer_id, uint8_t status,
                                      const char* detail) {
    if (!initialized_) return Status::NOT_INITIALIZED;

    // Payload v3.7 (spec §18.5): misma forma que el CONFIG_RESULT, para que el
    // decodificador del gateway sea el mismo con otro nombre.
    constexpr size_t kDetailMax = 64;
    uint8_t payload[5 + kDetailMax];
    std::memcpy(&payload[0], &xfer_id, sizeof(xfer_id));
    payload[4] = status;

    size_t n = 0;
    if (detail != nullptr) {
        n = strnlen(detail, kDetailMax);
        std::memcpy(&payload[5], detail, n);
    }

    return buildAndSend(hop_dst, node_id_, protocol::kAddrGateway, seq,
                        protocol::kFrameFwResult, ttl_,
                        payload, static_cast<uint8_t>(5 + n));
}

LoraP2P::Status LoraP2P::sendNodeHealth(uint16_t seq, uint8_t hop_dst,
                                        uint8_t fault, uint8_t reset_reason,
                                        uint16_t boots,
                                        uint16_t l1, uint16_t l2,
                                        uint16_t l3, uint16_t l4,
                                        uint8_t mb_debug_mode, uint32_t counters_since,
                                        const health::RadioRecovery& recovery,
                                        const health::RadioObservations& observations) {
    if (!initialized_) return Status::NOT_INITIALIZED;

    // El prefijo conserva los 25 bytes de §16; se añade la fecha de puesta a cero. Los contadores de recuperación van
    // en uint16: un nodo que supere las 65535 recuperaciones tiene un
    // problema que ningún contador va a resolver. El último byte es el modo
    // de depuración Modbus vigente, que el visor necesita para distinguir
    // "el bus va limpio" de "la depuración está apagada".
    uint8_t payload[51] = {};
    payload[0] = fault;
    payload[1] = reset_reason;
    std::memcpy(&payload[2],  &boots, sizeof(boots));
    std::memcpy(&payload[4],  &l1,    sizeof(l1));
    std::memcpy(&payload[6],  &l2,    sizeof(l2));
    std::memcpy(&payload[8],  &l3,    sizeof(l3));
    std::memcpy(&payload[10], &l4,    sizeof(l4));

    const uint32_t psend = tx_psend_;
    const uint32_t done  = tx_done_;
    const uint32_t rxv   = rx_valid_;
    std::memcpy(&payload[12], &psend, sizeof(psend));
    std::memcpy(&payload[16], &done,  sizeof(done));
    std::memcpy(&payload[20], &rxv,   sizeof(rxv));
    payload[24] = mb_debug_mode;
    std::memcpy(payload + 25, &counters_since, 4);
    if (recovery.reset != health::ResetOutcome::None) {
        std::memcpy(payload + 29, &recovery.attempted_at, 4);
        std::memcpy(payload + 33, &recovery.verified_at, 4);
        payload[37] = static_cast<uint8_t>(recovery.cause);
        payload[38] = static_cast<uint8_t>(recovery.reset);
    }
    std::memcpy(payload + 39, &observations.boots, 4);
    std::memcpy(payload + 43, &observations.boots_since, 4);
    std::memcpy(payload + 47, &observations.link_recovered_at, 4);

    return buildAndSend(hop_dst,
                        node_id_,
                        protocol::kAddrGateway,
                        seq,
                        protocol::kFrameNodeHealth,
                        ttl_,
                        payload,
                        sizeof(payload));
}

LoraP2P::Status LoraP2P::sendHeartbeat(uint16_t seq, uint32_t tx_ms,
                                       uint8_t hop_dst, bool nb_present,
                                       uint8_t nb_flags, uint8_t csq) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    // Payload v3.1 (spec §6): tx_ms, aire acumulado desde el boot, uint32
    // LE. El contador incluye este mismo heartbeat en cuanto se transmita
    // (la medida se cuenta a sí misma, como exige la norma). El supernodo
    // añade 2 bytes con su estado NB-IoT/MQTT (nb_flags, csq); los nodos
    // normales mandan solo los 4 de tx_ms.
    uint8_t payload[6];
    std::memcpy(payload, &tx_ms, sizeof(tx_ms));
    size_t len = sizeof(tx_ms);
    if (nb_present) {
        payload[4] = nb_flags;
        payload[5] = csq;
        len = 6;
    }
    return buildAndSend(hop_dst,
                        node_id_,
                        protocol::kAddrGateway,
                        seq,
                        protocol::kFrameHeartbeat,
                        ttl_,
                        payload,
                        len);
}

// Time-on-Air según la fórmula de Semtech (SX1276 datasheet §4.1.1.6):
// preámbulo de kPreambleSymbols + 4,25 símbolos, cabecera explícita, CRC
// PHY activo, y low data rate optimization con SF11/SF12 a 125 kHz.
uint32_t LoraP2P::airtimeMs(size_t len_bytes) const {
    const int sf = sf_;
    const int de = (sf >= 11 && bw_khz_ == 125) ? 1 : 0;
    const int cr = cr_index_ + 1;             // 0=4/5 -> 1
    // Símbolos de payload: 8 + ceil(max(8L - 4SF + 28 + 16, 0) / (4(SF-2DE))) * (CR+4)
    const int num = 8 * static_cast<int>(len_bytes) - 4 * sf + 28 + 16;
    const int den = 4 * (sf - 2 * de);
    const int nsym = 8 + ((num > 0) ? ((num + den - 1) / den) * (cr + 4) : 0);
    // Tsym en ms = 2^SF / BW(kHz). Total = (preambulo + 4.25 + nsym) * Tsym.
    const float tsym_ms = static_cast<float>(1u << sf) / bw_khz_;
    const float total = (kPreambleSymbols + 4.25f + nsym) * tsym_ms;
    return static_cast<uint32_t>(total) + 1;  // techo: nunca subestimar aire
}

LoraP2P::Status LoraP2P::forwardFrame(const RxFrame& f, uint8_t new_hop_dst) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    if (f.ttl == 0 || f.frame_type == replacement_radio::kType) return Status::INVALID_ARGS;

    // Relay (spec §2.5): hop_src, hop_dst y ttl se reescriben; origen,
    // destino final, seq, tipo y payload viajan intactos. Con security ON
    // el payload (ya descifrado en RX) se re-cifra con el nonce de este
    // salto y el sec_ts ORIGINAL del sobre (spec §14.2).
    return buildAndSend(new_hop_dst,
                        f.origin_id,
                        f.dest_id,
                        f.seq,
                        f.frame_type,
                        static_cast<uint8_t>(f.ttl - 1),
                        f.payload,
                        f.payload_length,
                        f.sec_ts, &f);
}

LoraP2P::Status LoraP2P::sendBeaconEcho(uint16_t beacon_seq,
                                        uint8_t own_hop,
                                        uint8_t own_parent,
                                        uint8_t ttl,
                                        uint32_t epoch,
                                        uint32_t sec_ts, const deviceid::Stamp& root) {
    if (!initialized_) return Status::NOT_INITIALIZED;

    // Payload BEACON v2.1 (spec §7.2): hop_count y padre del emisor de
    // este salto (el padre habilita la regla anti-bucle), flags reservado
    // y el epoch ORIGINAL del gateway (no se reescribe en el eco).
    // Con security ON, el eco re-cifra con el sec_ts ORIGINAL del beacon
    // y el hop_src propio en el nonce: es justo el caso que obligó a
    // meter hop_src en el nonce (payload reescrito por el re-emisor bajo
    // el mismo (origin, seq, sec_ts), spec §14.3).
    uint8_t payload[7] = {own_hop, own_parent, 0x00, 0, 0, 0, 0};
    std::memcpy(&payload[3], &epoch, sizeof(epoch));
    return buildAndSend(protocol::kAddrBroadcast,
                        protocol::kAddrGateway,   // origin: siempre el gateway
                        protocol::kAddrBroadcast,
                        beacon_seq,               // seq del gateway, inmutable
                        protocol::kFrameBeacon,
                        ttl,
                        payload,
                        sizeof(payload),
                        sec_ts, nullptr, &root);
}

LoraP2P::Status LoraP2P::sendNodeRegister(uint8_t hop_dst, uint8_t frag_idx,
                                          uint8_t frag_total,
                                          const uint8_t* frag,
                                          uint8_t frag_len) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    const size_t max_payload = sec_enabled_ ? protocol::kMaxPayloadSecure : protocol::kMaxPayload;
    if (frag == nullptr || frag_len == 0 || frag_total == 0 ||
        frag_idx >= frag_total ||
        static_cast<size_t>(frag_len) + 2 > max_payload) {
        return Status::INVALID_ARGS;
    }

    if (register_tx_fragment_ != UINT8_MAX) return Status::TX_FAILED;
    if (hop_dst == protocol::kAddrGateway && slowRegisterAirtime()) {
        // El inicio se evalúa en la radio libre. Encolar la parte ahora perdería su turno real.
        const size_t wire_bytes = (sec_enabled_ ? protocol::kSecOverhead : protocol::kOverhead) + 2 + frag_len;
        if (tx_in_flight_ || txQueued() || queueHeld() || !directRegisterFits(wire_bytes)) {
            direct_register_window_.deferBackoff();
            return Status::TX_FAILED;
        }
        if (directRegisterContention()) {
            const size_t beacon_bytes = (sec_enabled_ ? protocol::kSecOverhead : protocol::kOverhead) + 7;
            if (!direct_register_window_.contentionReady(frag_idx, millis(), airtimeMs(wire_bytes),
                    airtimeMs(beacon_bytes), slowRegisterAirtime(), esp_random)) return Status::REGISTER_BACKOFF;
            clearDirectRegisterBackoff();
        }
    }

    const bool slow_child = hop_dst != protocol::kAddrGateway && slowRegisterAirtime();
    if (slow_child && relayRegisterWindow.tracking(hop_dst, millis()) && (tx_in_flight_ || txQueued() || queueHeld() ||
                       !relayRegisterWindow.permits(hop_dst, millis()))) return Status::TX_FAILED;

    // Payload NODE_REGISTER (spec §13.2): frag_idx + frag_total + catálogo.
    uint8_t payload[protocol::kMaxPayload];
    payload[0] = frag_idx;
    payload[1] = frag_total;
    std::memcpy(&payload[2], frag, frag_len);

    // seq = 0 fijo: el registro queda fuera de la deduplicación de datos.
    const auto status = buildAndSend(hop_dst, node_id_, protocol::kAddrGateway,
                                     /*seq=*/0, protocol::kFrameNodeRegister, ttl_,
                                     payload, static_cast<uint8_t>(frag_len + 2));
    if (status == Status::OK) {
        register_tx_fragment_ = frag_idx;
        if (slow_child) relayRegisterWindow.close();
    }
    return status;
}

LoraP2P::Status LoraP2P::sendTelemetryCustody(uint16_t seq,
                                              uint32_t ts,
                                              const float* values,
                                              const uint8_t* st,
                                              uint8_t n_values,
                                              uint8_t sn_id, const uint8_t* path, uint8_t path_len) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    uint8_t payload[4u + 5u * kMaxValues];
    const size_t payload_len = encodeTelemetry(payload, ts, values, st, n_values);
    if (!payload_len) return Status::INVALID_ARGS;

    const uint8_t direct[] = {node_id_, sn_id};
    if (!path) { path=direct; path_len=2; }
    if (!routing::valid(path,path_len) || path_len<2 || path[0]!=node_id_ ||
        path[path_len-1]!=sn_id) return Status::INVALID_ARGS;
    uint8_t routed[80];
    const size_t len=routing::pack(routed,payload,payload_len,&node_id_,1,path,path_len);
    return sendRoute(path[1],sn_id,seq,protocol::kFrameTelemetryRoute,routed,len,path_len);
}

LoraP2P::Status LoraP2P::sendSnOffer(uint8_t requester, uint16_t seq,
                                     uint8_t quality, uint8_t queue_space,
                                     uint32_t epoch) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    // v2.3: payload de 6 B = quality, space, epoch (4 B LE).
    const uint8_t payload[6] = {
        quality, queue_space,
        static_cast<uint8_t>(epoch & 0xFF),
        static_cast<uint8_t>((epoch >> 8) & 0xFF),
        static_cast<uint8_t>((epoch >> 16) & 0xFF),
        static_cast<uint8_t>((epoch >> 24) & 0xFF),
    };
    return buildAndSend(requester, node_id_, requester, seq,
                        protocol::kFrameSnOffer, /*ttl=*/1,
                        payload, sizeof(payload));
}

LoraP2P::Status LoraP2P::sendAck(uint8_t dest, uint16_t own_seq,
                                 uint16_t ack_seq, uint8_t status, uint8_t via, uint32_t boot, uint32_t ts) {
    if (!initialized_) return Status::NOT_INITIALIZED;
    uint8_t payload[11] = {
        static_cast<uint8_t>(ack_seq & 0xFF),
        static_cast<uint8_t>((ack_seq >> 8) & 0xFF),
        status,
    };
    memcpy(payload+3,&boot,4); memcpy(payload+7,&ts,4);
    // Receptor final directo (custodia): sin relay, ttl=1.
    return buildAndSend(via ? via : dest, node_id_, dest, own_seq,
                        protocol::kFrameAck, via ? routing::kMaxPath : 1,
                        payload, sizeof(payload));
}

LoraP2P::Status LoraP2P::buildAndSend(uint8_t hop_dst,
                                      uint8_t origin_id,
                                      uint8_t dest_id,
                                      uint16_t seq,
                                      uint8_t frame_type,
                                      uint8_t ttl,
                                      const uint8_t* payload,
                                      uint8_t payload_length) {
    // Trama propia: el sec_ts del sobre es el de esta transmisión.
    return buildAndSend(hop_dst, origin_id, dest_id, seq, frame_type, ttl,
                        payload, payload_length,
                        sec_enabled_ ? ownSecTs(seq) : 0);
}

LoraP2P::Status LoraP2P::buildAndSend(uint8_t hop_dst,
                                      uint8_t origin_id,
                                      uint8_t dest_id,
                                      uint16_t seq,
                                      uint8_t frame_type,
                                      uint8_t ttl,
                                      const uint8_t* payload,
                                      uint8_t payload_length,
                                      uint32_t sec_ts, const RxFrame* identity,
                                      const deviceid::Stamp* echo_origin, bool replacement_transport,
                                      bool gateway_recovery_transport, bool gateway_recovery_operational) {
    using namespace protocol;

    const bool telemetry = frame_type==kFrameTelemetry || frame_type==kFrameTelemetryRoute;
    const bool sample_override=sample_override_;
    if (telemetry) sample_override_=false;
    const bool replacement = frame_type == replacement_radio::kType;
    const bool recovery = frame_type == gateway_recovery_radio::kType;
    auto* operative_cipher = sec_enabled_ && ccm_ready_ ? &ccm_ : nullptr;
    auto* cipher = recovery && !gateway_recovery_operational ? gatewayRecoveryCipher() : operative_cipher;
    const bool candidate_send = replacement && replacement_candidate_ && !identity
        && origin_id == replacement_radio::kVirtual;
    if (replacement != replacement_transport || recovery != gateway_recovery_transport
            || (replacement && (!replacementConfigured() || firmware_only_))
            || ((sec_enabled_ || recovery) && !cipher)
            || (recovery && !gateway_recovery_route_.active(millis()))
            || (gateway_recovery_operational && (!recovery || hop_dst != kAddrBroadcast || dest_id != kAddrBroadcast))
            || (replacement_candidate_ && !candidate_send)
            || ((candidate_send || recovery) ? !deviceid::ready() : deviceid::blocked(node_id_))
            || (!candidate_send && !recovery && dest_id && deviceid::blocked(dest_id))) return Status::INVALID_ARGS;
    if (payload_length > (cipher ? kMaxPayloadSecure : kMaxPayload)) {
        return Status::INVALID_ARGS;
    }

    // La traza cambia al reenviar: cada transmisión usa un nonce nuevo.
    if (sec_enabled_ && (frame_type==kFrameTelemetryRoute ||
        frame_type==kFrameSnRouteRequest || frame_type==kFrameSnRouteOffer)) {
        static uint32_t last_route_ts=0;
        const uint32_t current=nodeclock::epochNow();
        if (current>sec_ts) sec_ts=current;
        if (sec_ts<=last_route_ts) sec_ts=last_route_ts+1;
        last_route_ts=sec_ts;
    }
    uint8_t frame[kOverhead + kMaxPayload] = {};
    deviceid::Stamp origin = deviceid::own(), destination;
    if (identity) origin=identity->identity;
    else if (echo_origin) origin=*echo_origin;
    else if (telemetry && sample_override) origin=sample_identity_;
    else if (!candidate_send && origin_id!=node_id_ && !deviceid::peer(origin_id,origin)) return Status::INVALID_ARGS;
    uint8_t present=0; for(uint8_t value:origin.uid) present|=value;
    if (!present || !origin.boot) return Status::INVALID_ARGS;
    memcpy(frame+kOffOriginUid,origin.uid,6);
    memcpy(frame+kOffOriginBoot,&origin.boot,4);
    memcpy(frame+kOffCatalog,origin.catalog,8);
    if (dest_id) {
        if (identity) memcpy(frame+kOffDestUid,identity->dest_uid,6);
        else if (replacement && dest_id == kAddrGateway)
            memcpy(frame+kOffDestUid, replacement_gateway_uid_, replacement_radio::kUidBytes);
        else if (recovery && dest_id == kAddrGateway)
            memcpy(frame+kOffDestUid, gateway_recovery_route_.invitation.replacement.data(), gateway_recovery_radio::kUidBytes);
        else if (deviceid::peer(dest_id,destination)) memcpy(frame+kOffDestUid,destination.uid,6);
        else return Status::INVALID_ARGS;
    }
    uint32_t tx_boot=0, tx_counter=0;
    if (!deviceid::nextNonce(frame+kOffTxUid,tx_boot,tx_counter)
            || (candidate_send && tx_boot != origin.boot)) return Status::TX_FAILED;
    memcpy(frame+kOffTxBoot,&tx_boot,4);
    frame[kOffTxCounter]=uint8_t(tx_counter);
    frame[kOffTxCounter+1]=uint8_t(tx_counter>>8);
    frame[kOffTxCounter+2]=uint8_t(tx_counter>>16);

    frame[kOffSchema]     = kSchemaVersion;
    frame[kOffNetworkId]  = network_id_;
    frame[kOffHopSrc]     = candidate_send ? replacement_radio::kVirtual : node_id_;
    frame[kOffHopDst]     = hop_dst;
    frame[kOffOriginId]   = origin_id;
    frame[kOffDestId]     = dest_id;
    frame[kOffSeqLow]     = static_cast<uint8_t>(seq & 0xFF);
    frame[kOffSeqHigh]    = static_cast<uint8_t>((seq >> 8) & 0xFF);
    frame[kOffFrameType]  = frame_type;
    frame[kOffTtl]        = ttl;
    frame[kOffPayloadLen] = payload_length;

    size_t crc_input_len;

    if (cipher) {
        // Sobre v2.2 (spec §14.2): sec_ts en claro + payload cifrado + MIC.
        std::memcpy(&frame[kOffSecTs], &sec_ts, sizeof(sec_ts));

        uint8_t nonce[kNonceBytes];
        uint8_t aad[kHeaderBytes + kSecTsBytes];
        buildNonce(nonce, frame, sec_ts);
        buildAad(aad, frame, sec_ts);

        // CCM cifra in-place-compatible (entrada y salida separadas aquí)
        // y deja el MIC de 4 B a continuación del ciphertext. Con
        // payload_length == 0 (HEARTBEAT) autentica cabecera y sec_ts.
        const int rc = mbedtls_ccm_encrypt_and_tag(
            cipher, payload_length,
            nonce, kNonceBytes,
            aad, sizeof(aad),
            payload_length > 0 ? payload : frame /*dummy no leído*/,
            &frame[kOffSecPayload],
            &frame[kOffSecPayload + payload_length], kMicBytes);
        if (rc != 0) {
            tx_errors_++;
            return Status::TX_FAILED;
        }
        crc_input_len = kHeaderBytes + kSecTsBytes + payload_length + kMicBytes;
    } else {
        if (payload_length > 0 && payload != nullptr) {
            std::memcpy(&frame[kOffPayload], payload, payload_length);
        }
        crc_input_len = kHeaderBytes + payload_length;
    }

    // CRC sobre todos los bytes anteriores (con security ON incluye
    // sec_ts, ciphertext y MIC; cada relay lo recalcula, spec §14.2).
    const uint16_t crc = crc16(frame, crc_input_len);
    frame[crc_input_len]     = static_cast<uint8_t>(crc & 0xFF);
    frame[crc_input_len + 1] = static_cast<uint8_t>((crc >> 8) & 0xFF);

    uint32_t sample_ts = 0;
    if (identity && frame_type == kFrameNodeRegister && root_beacon_relay_ &&
        !firmware_only_ && hop_dst == kAddrGateway && slowRegisterAirtime())
        return sendRelayRegister(*identity, frame, crc_input_len + kCrcBytes);
    if (frame_type == kFrameAck && identity && origin_id == kAddrGateway && dest_id != node_id_)
        return sendRelayAck(*identity, frame, crc_input_len + kCrcBytes);
    if (frame_type == kFrameTelemetryRoute) {
        routing::Telemetry sample;
        if (routing::decode(payload, payload_length, origin_id, node_id_, dest_id, sample)) {
            memcpy(&sample_ts, sample.base, sizeof(sample_ts));
            if (identity) return sendRelaySample(*identity, frame, crc_input_len + kCrcBytes, sample_ts);
        }
    }
    if (replacement) {
        // La capa provisional revalida el plazo antes de reintentar. No se encola una trama autorizada.
        if (tx_uncertain_ || tx_in_flight_ || queueHeld() || txQueued()) return Status::TX_FAILED;
        startTx(frame, crc_input_len + kCrcBytes, 0, gatewayHops(frame, crc_input_len + kCrcBytes));
        return Status::OK;
    }
    return sendRaw(frame, crc_input_len + kCrcBytes, sample_ts);
}

LoraP2P::Status LoraP2P::sendRelayRegister(const RxFrame& received, const uint8_t* frame, size_t len) {
    using namespace protocol;
    if (received.frame_type != kFrameNodeRegister || received.hop_dst != node_id_ || !received.hop_src ||
        received.hop_src == kAddrGateway || received.hop_src == node_id_ || !received.origin_id ||
        received.origin_id == node_id_ || received.origin_id == kAddrGateway || received.dest_id != kAddrGateway ||
        !received.ttl || received.payload_length < 3 || received.payload[0] >= received.payload[1] ||
        !isForwardedRegister(frame, len) || frame[kOffHopDst] != kAddrGateway) return Status::INVALID_ARGS;
    if (tx_uncertain_ || len > sizeof(relay_register_.frame) || relay_register_.len) {
        ++tx_dropped_;
        return Status::TX_FAILED;
    }
    memcpy(relay_register_.frame, frame, len);
    relay_register_.len = static_cast<uint8_t>(len);
    relay_register_.tries = 0;
    // La parte recibida completa el turno del hijo; las demás reservas siguen vigentes.
    relay_listen_ms_ = 0;
    startNextQueued();
    return Status::OK;
}

void LoraP2P::writePsend(const uint8_t* frame, size_t len) {
    // AT+PSEND=<hex> escrito directamente, sin esperar el OK: el write()
    // de la librería bloquea 200 ms leyendo la UART y se tragaría el ACK
    // (ver comentario de cabecera en lora.h). El OK y los errores llegan
    // como líneas asíncronas que poll() procesa.
    static const char hexmap[] = "0123456789ABCDEF";

    // Contabilidad de la escritura antes de emitirla: queda pendiente de su
    // TXP2P DONE hasta que el módulo responda (salud del TX, ver lora.h).
    tx_psend_++;
    psend_ok_seen_ = false;
    last_psend_ms_ = millis();
    // Momento de la PRIMERA escritura que quedó esperando: es contra ésta
    // contra la que mide el criterio por espera de checkMute().
    if (psend_no_done_ == 0) oldest_pending_ms_ = last_psend_ms_;
    if (psend_no_done_ < 255) psend_no_done_++;

    // El DMA de RUI3 interrumpe la recepción al llenar su búfer de 128 bytes.
    // Se espacia la orden larga sin añadir delimitadores ni vaciar la recepción.
    constexpr char prefix[] = "AT+PSEND=";
    constexpr size_t kRakRxDmaBytes = 128;
    constexpr size_t kSerialChunkBytes = 32;
    constexpr uint32_t kSerialChunkGapMs = 2;
    constexpr size_t prefix_bytes = sizeof(prefix) - 1;
    const bool paced = prefix_bytes + len * 2 + 2 > kRakRxDmaBytes;
    size_t chunk_bytes = prefix_bytes;
    const auto reserve_pair = [&] {
        if (paced && chunk_bytes + 2 > kSerialChunkBytes) {
            uart_->flush(true);
            delay(kSerialChunkGapMs);
            chunk_bytes = 0;
        }
        chunk_bytes += 2;
    };
    uart_->print(prefix);
    for (size_t i = 0; i < len; ++i) {
        reserve_pair();
        uart_->write(hexmap[(frame[i] >> 4) & 0x0F]);
        uart_->write(hexmap[frame[i] & 0x0F]);
    }
    reserve_pair();
    uart_->print("\r\n");
}

LoraP2P::EchoTurn LoraP2P::echoTurn(const uint8_t* frame, size_t len, uint32_t now) const {
    using namespace protocol;
    if (!echo_check_ || !isRelayEcho(frame, len) || !slowRegisterAirtime()) return EchoTurn::Ready;
    uint32_t boot;
    memcpy(&boot, frame + kOffOriginBoot, sizeof(boot));
    const uint16_t seq = frame[kOffSeqLow] | (uint16_t(frame[kOffSeqHigh]) << 8);
    if (!echo_check_(frame + kOffOriginUid, boot, seq, now)) return EchoTurn::Obsolete;
    // Mesh procesa los anuncios admitidos al volver de poll(). Si llega uno
    // justo antes del reintento, se espera a conocer el padre y la secuencia.
    if (uart_ && uart_->available()) return EchoTurn::Wait;
    for (size_t i = 0; i < ring_count_; ++i) {
        if (ring_[(ring_head_ + i) % kRxRing].frame_type == kFrameBeacon) return EchoTurn::Wait;
    }
    return EchoTurn::Ready;
}

void LoraP2P::discardObsoleteEchoes(uint32_t now) {
    size_t kept = 0;
    for (size_t i = 0; i < txq_count_; ++i) {
        const auto& slot = txq_[(txq_head_ + i) % kTxQueue];
        if (echoTurn(slot.buf, slot.len, now) == EchoTurn::Obsolete) {
            ++tx_dropped_;
            continue;
        }
        if (kept != i) txq_[(txq_head_ + kept) % kTxQueue] = slot;
        ++kept;
    }
    txq_count_ = kept;
}

LoraP2P::Status LoraP2P::sendRaw(const uint8_t* frame, size_t len, uint32_t sample_ts) {
    if (!firmwareFrameAllowed(frame,len)) return Status::TX_FAILED;
    if (tx_uncertain_) return Status::TX_FAILED;
    const auto echo = echoTurn(frame, len, millis());
    if (echo == EchoTurn::Obsolete) return Status::TX_FAILED;
    if (root_beacon_relay_ && !firmware_only_ && isRelayEcho(frame, len) && slowRegisterAirtime()) {
        if (len > sizeof(relay_echo_)) return Status::TX_FAILED;
        // El anuncio vigente sustituye al anterior aunque la cola de muestras esté llena.
        memcpy(relay_echo_, frame, len);
        relay_echo_len_ = static_cast<uint8_t>(len);
        relay_echo_queued_ms_ = millis();
        startNextQueued();
        return Status::OK;
    }
    // Una parte admitida o su WELCOME puede terminar únicamente la escucha del registro.
    // Las reservas de ACK, Modbus y mantenimiento conservan sus propios plazos.
    const uint32_t prior_relay_listen_ms = relay_listen_ms_;
    if (relay_listen_ms_ && (isForwardedRegister(frame, len) ||
        (len >= protocol::kHeaderBytes &&
         (frame[protocol::kOffFrameType] == protocol::kFrameWelcome || frame[protocol::kOffFrameType] == protocol::kFrameAck) &&
         frame[protocol::kOffOriginId] == protocol::kAddrGateway && frame[protocol::kOffDestId] != node_id_))) {
        relay_listen_ms_ = 0;
    }
    // Con una escritura en vuelo la trama se perdería en silencio, y durante
    // la ventana de guarda del ACK se llevaría por delante la confirmación de
    // la telemetría recién enviada. En los dos casos espera turno (ver la
    // cola de transmisión y holdQueue en lora.h).
    if (relay_ack_len_ || relay_sample_.len || ((relay_echo_len_ || relayRegisterWaiting()) && localRoutine(frame, len))) startNextQueued();
    if (echo == EchoTurn::Wait || tx_in_flight_ || queueHeld() || routineOverlapsBeacon(frame, len, millis())) {
        if (!enqueueTx(frame, len, sample_ts)) {
            relay_listen_ms_ = prior_relay_listen_ms;
            tx_dropped_++;
            return Status::TX_FAILED;
        }
        return Status::OK;
    }

    startTx(frame, len, sample_ts, gatewayHops(frame, len));
    return Status::OK;
}

void LoraP2P::startTx(const uint8_t* frame, size_t len, uint32_t sample_ts, uint8_t gateway_hops) {
    // Guarda la última trama por si el CAD reporta el canal ocupado
    // (AT_BUSY_ERROR) y hay que reenviarla rápido (LBT, mac.md §4.3). Solo se
    // llega aquí sin nada en vuelo, así que ningún reintento rápido de una
    // trama anterior queda a medias: mientras lo hay, los envíos se encolan.
    relay_priority_tx_ = false;
    last_sample_ts_ = sample_ts;
    last_gateway_hops_ = gateway_hops;
    last_relay_sample_sent_ = false;
    if (len <= sizeof(last_tx_)) {
        std::memcpy(last_tx_, frame, len);
        last_tx_len_ = len;
    } else {
        last_tx_len_ = 0;  // no cabe: sin reintento rápido
    }
    busy_at_ms_ = 0;
    busy_retry_pending_ = false;
    busy_tries_ = 0;

    // Margen antes de dar la escritura por perdida: dos veces el aire de la
    // trama más medio segundo, para cubrir los SF altos sin fijar un número
    // que habría que revisar con cada cambio de radio.
    tx_in_flight_       = true;
    in_flight_at_ms_    = millis();
    in_flight_guard_ms_ = airtimeMs(len) * 2 + 500;

    writePsend(frame, len);
}

bool LoraP2P::enqueueTx(const uint8_t* frame, size_t len, uint32_t sample_ts) {
    if (txq_count_ == kTxQueue || isRelayEcho(frame, len)) discardObsoleteEchoes(millis());
    if (txq_count_ >= kTxQueue || len > sizeof(txq_[0].buf)) return false;
    const size_t tail = (txq_head_ + txq_count_) % kTxQueue;
    std::memcpy(txq_[tail].buf, frame, len);
    txq_[tail].len = len;
    txq_[tail].sample_ts = sample_ts;
    txq_[tail].gateway_hops = gatewayHops(frame, len);
    txq_count_++;
    return true;
}

uint8_t LoraP2P::gatewayHops(const uint8_t* frame, size_t len) const {
    using namespace protocol;
    if (len < kHeaderBytes || frame[kOffFrameType] != kFrameTelemetryRoute || frame[kOffDestId] != kAddrGateway) return 0;
    const uint8_t parent = frame[kOffHopDst];
    if (parent == kAddrGateway) return 1;
    const uint8_t hops = gateway_hops_callback_ ? gateway_hops_callback_(parent) : 0;
    return hops >= 2 && hops < routing::kMaxPath ? hops : routing::kMaxPath - 1;
}

uint32_t LoraP2P::gatewayAckWait(size_t len, uint8_t hops) const {
    if (!hops) return ack_guard_ms_;
    // Tras DONE queda un byte adicional de traza por cada reenvío de la muestra.
    // Cada transmisión pendiente dispone de 32 símbolos para CAD y 250 ms para procesar el giro.
    const uint32_t turnaround = 250 + ((32u << sf_) + bw_khz_ - 1) / bw_khz_;
    const size_t ack_bytes = (sec_enabled_ ? protocol::kSecOverhead : protocol::kOverhead) + kAckPayloadBytes;
    uint32_t wait = hops * (airtimeMs(ack_bytes) + turnaround);
    for (uint8_t step = 1; step < hops; ++step) wait += airtimeMs(len + step) + turnaround;
    const uint32_t floor_ms = ack_guard_ms_ > 500 ? ack_guard_ms_ : 500;
    return wait < floor_ms ? floor_ms : wait;
}

void LoraP2P::notifyTxResult(const uint8_t* frame, size_t len, uint32_t sample_ts, bool sent) {
    using namespace protocol;
    if (len < kHeaderBytes) return;
    const bool own = frame[kOffOriginId] == node_id_;
    if (frame[kOffFrameType] == kFrameTelemetryRoute) {
        const uint16_t seq = uint16_t(frame[kOffSeqLow]) | (uint16_t(frame[kOffSeqHigh]) << 8);
        uint32_t boot;
        memcpy(&boot, frame + kOffOriginBoot, sizeof(boot));
        const uint32_t at = millis();
        if (sent) ack_guard_duration_ms_ = gatewayAckWait(len, last_gateway_hops_);
        const bool tracked = own && telemetry_tx_callback_ &&
            telemetry_tx_callback_(seq, frame[kOffDestId], boot, sample_ts, frame + kOffOriginUid, frame + kOffDestUid, at, sent);
        const bool relay = !own && sample_ts && last_gateway_hops_;
        if (sent && relay) last_relay_sample_sent_ = true;
        if (sent && ((tracked && ack_guard_ms_) || relay)) {
            ack_guard_started_ms_ = at;
            ack_guard_active_ = true;
        }
    } else if (own && frame[kOffFrameType] == kFrameNodeRegister && frame[kOffHopSrc] == node_id_ &&
               frame[kOffDestId] == kAddrGateway && register_tx_fragment_ != UINT8_MAX) {
        const uint8_t fragment = register_tx_fragment_;
        register_tx_fragment_ = UINT8_MAX;
        if (register_tx_callback_) register_tx_callback_(fragment, frame[kOffHopDst], millis(), sent);
    }
}

void LoraP2P::clearInFlight() {
    releaseInFlight();
    startNextQueued();
}

void LoraP2P::startNextQueued() {
    const uint32_t now = millis();
    if (rx_rearm_ != RxRearm::Idle || tx_uncertain_ || tx_in_flight_ || independentHold(now) || ackGuardRemaining(now)) return;
    if (relay_ack_len_) {
        startTx(relay_ack_, relay_ack_len_, 0, 0);
        relay_priority_tx_ = true;
        relay_ack_len_ = 0;
        return;
    }
    if (relay_sample_.len) {
        const size_t len = relay_sample_.len;
        relay_sample_.len = 0;
        if (firmwareFrameAllowed(relay_sample_.buf, len) && gateway_hops_callback_ &&
            gateway_hops_callback_(relay_sample_.buf[protocol::kOffHopDst])) {
            startTx(relay_sample_.buf, len, relay_sample_.sample_ts, relay_sample_.gateway_hops);
            relay_priority_tx_ = true;
            return;
        }
        ++tx_dropped_;
    }
    if (relayListenActive(now)) return;
    discardObsoleteEchoes(now);
    const auto echo = relay_echo_len_ ? echoTurn(relay_echo_, relay_echo_len_, now) : EchoTurn::Ready;
    if (relay_echo_len_ && (echo == EchoTurn::Obsolete || echoExpired(now, relay_echo_queued_ms_, relay_echo_len_))) {
        diag::log("DEBUG", "node.mesh", "mesh.beacon_echo_expired", "delay_ms=%lu",
                  static_cast<unsigned long>(now - relay_echo_queued_ms_));
        relay_echo_len_ = 0;
        ++tx_dropped_;
    }
    const bool routine_waits = txq_count_ && routineOverlapsBeacon(txq_[txq_head_].buf, txq_[txq_head_].len, now);
    if (relay_echo_len_ || relayRegisterWaiting() || routine_waits) {
        const size_t control = firstProtocolFrame();
        if (control != txq_count_) {
            moveToQueueHead(control);
        } else if (relayRegisterWaiting()) {
            if ((!relay_register_.tries || int32_t(now - relay_register_.retry_at) >= 0) &&
                directRegisterFits(relay_register_.len, true)) {
                relay_register_.in_flight = true;
                startTx(relay_register_.frame, relay_register_.len, 0, 0);
                busy_tries_ = relay_register_.tries;
                return;
            }
            // No se invita a otra parte mientras ésta espera. La cola de control sigue disponible.
            if (routine_waits) return;
        } else if (relay_echo_len_) {
            if (echo == EchoTurn::Wait) return;
            startTx(relay_echo_, relay_echo_len_, 0, 0);
            root_echo_in_flight_ = true;
            relay_echo_reference_ms_ = relay_echo_queued_ms_;
            relay_echo_len_ = 0;
            return;
        } else return;
    }
    if (!txq_count_) return;
    if (echoTurn(txq_[txq_head_].buf, txq_[txq_head_].len, now) == EchoTurn::Wait) {
        size_t idx = 1;
        for (; idx < txq_count_; ++idx) {
            const auto& slot = txq_[(txq_head_ + idx) % kTxQueue];
            if (!localRoutine(slot.buf, slot.len) && echoTurn(slot.buf, slot.len, now) == EchoTurn::Ready) break;
        }
        if (idx == txq_count_) return;
        moveToQueueHead(idx);
    }

    // La copia a last_tx_ ocurre dentro de startTx antes de que la ranura
    // pueda reutilizarse.
    const size_t idx = txq_head_;
    txq_head_ = (txq_head_ + 1) % kTxQueue;
    txq_count_--;
    const bool child = slowChildRegister(txq_[idx].buf, txq_[idx].len);
    const uint8_t parent = child ? txq_[idx].buf[protocol::kOffHopDst] : 0;
    // El eco puede reaparecer mientras una parte de la ronda convencional está en cola.
    if (!firmwareFrameAllowed(txq_[idx].buf,txq_[idx].len) ||
        (child && (relayRegisterWindow.stale(parent) || !relayRegisterWindow.permits(parent, millis())))) {
        notifyTxResult(txq_[idx].buf,txq_[idx].len,txq_[idx].sample_ts,false);
        startNextQueued();
        return;
    }
    if (child) relayRegisterWindow.close();
    startTx(txq_[idx].buf, txq_[idx].len, txq_[idx].sample_ts, txq_[idx].gateway_hops);
}

bool LoraP2P::firmwareFrameAllowed(const uint8_t* frame,size_t length) const {
    if (replacement_candidate_ && (!frame || length < protocol::kHeaderBytes
            || frame[protocol::kOffFrameType] != replacement_radio::kType)) return false;
    if (frame && length >= protocol::kHeaderBytes && frame[protocol::kOffFrameType] == gateway_recovery_radio::kType)
        return !firmware_only_ && gateway_recovery_route_.active(millis());
    if (!firmware_only_) return true;
    if (!frame || length<protocol::kHeaderBytes) return false;
    using namespace protocol;
    switch(frame[kOffFrameType]) {
        case kFrameAck: case kFrameHeartbeat: case kFrameBeacon:
        case kFrameNodeRegister: case kFrameWelcome: case kFrameNodeHealth:
        case kFrameCatalogRoute: case kFrameCatalogRouteAck:
        case kFrameFwNetworkControl: case kFrameFwNetworkData: case kFrameFwNetworkResult:
        case kFrameFwReport: case kFrameFwReportAck: case kFrameFwResult:
        case kFrameNodePing: case kFrameNodePong: return true;
        case kFrameSnRequest: case kFrameSnOffer:
        case kFrameSnRouteRequest: case kFrameSnRouteOffer: return true;
        default: return false;
    }
}

void LoraP2P::holdQueue(uint32_t ms) {
    const uint32_t until = millis() + ms;
    // Una retención nueva conserva el plazo mayor de las operaciones en curso.
    if (hold_until_ms_ != 0 && static_cast<int32_t>(millis() - hold_until_ms_) < 0 &&
        static_cast<int32_t>(until - hold_until_ms_) <= 0) return;
    hold_until_ms_ = until;
    if (hold_until_ms_ == 0) hold_until_ms_ = 1;  // 0 significa sin retención
}

bool LoraP2P::otherQueueHeld() const {
    const uint32_t now = millis();
    return relayListenActive(now) || independentHold(now);
}

uint32_t LoraP2P::ackGuardRemaining(uint32_t now) const {
    const uint32_t elapsed = now - ack_guard_started_ms_;
    return ack_guard_active_ && elapsed < ack_guard_duration_ms_ ? ack_guard_duration_ms_ - elapsed : 0;
}

bool LoraP2P::queueHeld() const {
    return rx_rearm_ != RxRearm::Idle || otherQueueHeld() || ackGuardRemaining(millis()) != 0;
}

bool LoraP2P::ackMatchesLastSample(const RxFrame& ack, uint16_t seq, uint32_t boot, uint32_t ts) const {
    using namespace protocol;
    if (last_tx_len_ < kHeaderBytes || !boot || !ts || ts != last_sample_ts_) return false;
    uint32_t sent_boot;
    memcpy(&sent_boot, last_tx_ + kOffOriginBoot, sizeof(sent_boot));
    const uint16_t sent_seq = uint16_t(last_tx_[kOffSeqLow]) | (uint16_t(last_tx_[kOffSeqHigh]) << 8);
    return sent_seq == seq && sent_boot == boot && ack.origin_id == last_tx_[kOffDestId] &&
           ack.dest_id == last_tx_[kOffOriginId] && !memcmp(ack.identity.uid, last_tx_ + kOffDestUid, 6) &&
           !memcmp(ack.dest_uid, last_tx_ + kOffOriginUid, 6);
}

LoraP2P::Status LoraP2P::sendRelaySample(const RxFrame& received, const uint8_t* frame, size_t len, uint32_t sample_ts) {
    using namespace protocol;
    if (!relayListenActive(millis()) || !sample_ts || received.frame_type != kFrameTelemetryRoute ||
        received.hop_dst != node_id_ || received.origin_id == node_id_ || received.dest_id != kAddrGateway ||
        len < kHeaderBytes || !gateway_hops_callback_ || !gateway_hops_callback_(frame[kOffHopDst])) {
        return sendRaw(frame, len, sample_ts);
    }
    if (tx_uncertain_ || !firmwareFrameAllowed(frame, len) || len > sizeof(relay_sample_.buf)) return Status::TX_FAILED;
    auto same_sample = [&](const uint8_t* previous, size_t previous_len, uint32_t previous_ts) {
        return previous_len >= kHeaderBytes && previous_ts == sample_ts &&
               previous[kOffFrameType] == kFrameTelemetryRoute && previous[kOffDestId] == kAddrGateway &&
               previous[kOffOriginId] == received.origin_id && previous[kOffHopDst] == frame[kOffHopDst] &&
               !memcmp(previous + kOffSeqLow, frame + kOffSeqLow, 2) &&
               !memcmp(previous + kOffOriginUid, frame + kOffOriginUid, sizeof(received.identity.uid)) &&
               !memcmp(previous + kOffOriginBoot, frame + kOffOriginBoot, sizeof(received.identity.boot));
    };
    if ((tx_in_flight_ || ackGuardRemaining(millis())) && same_sample(last_tx_, last_tx_len_, last_sample_ts_))
        return Status::OK;
    if (relay_sample_.len) {
        if (same_sample(relay_sample_.buf, relay_sample_.len, relay_sample_.sample_ts)) return Status::OK;
        return sendRaw(frame, len, sample_ts);
    }
    memcpy(relay_sample_.buf, frame, len);
    relay_sample_.len = len;
    relay_sample_.sample_ts = sample_ts;
    relay_sample_.gateway_hops = gatewayHops(frame, len);
    startNextQueued();
    return Status::OK;
}

LoraP2P::Status LoraP2P::sendRelayAck(const RxFrame& ack, const uint8_t* frame, size_t len) {
    using namespace protocol;
    if (last_relay_sample_sent_ && ack.frame_type == kFrameAck &&
        ack.origin_id == kAddrGateway && ack.dest_id != node_id_ && ack.payload_length == kAckPayloadBytes &&
        ack.payload[2] == kAckOk) {
        const uint16_t seq = uint16_t(ack.payload[0]) | (uint16_t(ack.payload[1]) << 8);
        uint32_t boot, ts;
        memcpy(&boot, ack.payload + 3, sizeof(boot));
        memcpy(&ts, ack.payload + 7, sizeof(ts));
        if (ackMatchesLastSample(ack, seq, boot, ts)) {
            if (relay_ack_len_) return Status::OK;
            if (tx_uncertain_ || len > sizeof(relay_ack_) || !firmwareFrameAllowed(frame, len)) return Status::TX_FAILED;
            memcpy(relay_ack_, frame, len);
            relay_ack_len_ = static_cast<uint8_t>(len);
            ack_guard_active_ = false;
            startNextQueued();
            return Status::OK;
        }
    }
    return sendRaw(frame, len);
}

uint32_t LoraP2P::releaseAckGuard(const RxFrame& ack, uint16_t seq, uint32_t boot, uint32_t ts) {
    const uint32_t remaining = ackGuardRemaining(millis());
    if (!remaining || ack.dest_id != node_id_ || !ackMatchesLastSample(ack, seq, boot, ts)) return 0;
    ack_guard_active_ = false;
    startNextQueued();
    return remaining;
}

void LoraP2P::failRxRearm(const char* reason) {
    diag::log("ERROR", "node.radio", "radio.rx_rearm", "stage=%s result=%s",
              rx_rearm_ == RxRearm::AwaitStop ? "stop" : "listen", reason);
    rx_rearm_ = RxRearm::Failed;
    tx_uncertain_ = true;
    if (!mute_flagged_) {
        mute_flagged_ = true;
        recordMute("rx_rearm_failed");
    }
    if (tx_in_flight_) notifyTxResult(last_tx_, last_tx_len_, last_sample_ts_, false);
    clearInFlight();
}

bool LoraP2P::advanceRxRearm() {
    // La UART ya se ha leído hasta el final. Cada orden recibe su propio terminal.
    if (rx_rearm_ == RxRearm::Stop || rx_rearm_ == RxRearm::Listen) {
        const bool stop = rx_rearm_ == RxRearm::Stop;
        rx_rearm_ = stop ? RxRearm::AwaitStop : RxRearm::AwaitListen;
        rx_rearm_sent_ms_ = millis();
        if (stop) diag::log("DEBUG", "node.radio", "radio.rx_rearm", "stage=stop result=start");
        uart_->print(stop ? "AT+PRECV=0" : "AT+PRECV=65533");
        uart_->print("\r\n");
        return uart_->available() > 0;
    }
    if ((rx_rearm_ == RxRearm::AwaitStop || rx_rearm_ == RxRearm::AwaitListen) && millis() - rx_rearm_sent_ms_ >= 1500)
        failRxRearm("timeout");
    return false;
}

bool LoraP2P::handleRxRearmReply(const char* line) {
    if (rx_rearm_ == RxRearm::Idle || !strncmp(line, "+EVT:", 5)) return false;
    // Se descartan terminales anteriores que ya estaban en el búfer antes
    // de escribir la orden siguiente. Los eventos de radio siguen su curso.
    if (rx_rearm_ != RxRearm::AwaitStop && rx_rearm_ != RxRearm::AwaitListen) return true;
    if (!strcmp(line, "OK")) {
        const bool stop = rx_rearm_ == RxRearm::AwaitStop;
        rx_rearm_ = stop ? RxRearm::Listen : RxRearm::Idle;
        diag::log("DEBUG", "node.radio", "radio.rx_rearm", "stage=%s result=ok", stop ? "stop" : "listen");
    } else if (!strncmp(line, "AT_", 3) || !strcmp(line, "ERROR") || !strcmp(line, "COMMAND_LOCKED")) {
        failRxRearm("error");
    }
    return true;
}

void LoraP2P::poll() {
    const uint32_t now = millis();
    if ((gateway_recovery_route_.upstream && !gateway_recovery_route_.active(now))
            || (gateway_recovery_ccm_ready_ && !gateway_recovery_key_scope_.active(now))) clearGatewayRecoveryTransport();
    if (!initialized_ || uart_ == nullptr) return;
    if (!relayListenActive(millis())) relay_listen_ms_ = 0;
    if (!ackGuardRemaining(millis())) ack_guard_active_ = false;
    if (!otherQueueHeld()) hold_until_ms_ = 0;

    // Se procesan los eventos de recepción también durante el rearme tras CAD.
    while (uart_->available() > 0 || advanceRxRearm()) {
        const char c = static_cast<char>(uart_->read());
        if (c == '\n' || c == '\r') {
            if (line_len_ > 0 && !line_discard_) {
                line_[line_len_] = '\0';
                handleLine(line_);
                line_len_ = 0;
            }
            line_len_ = 0;
            line_discard_ = false;
            continue;
        }
        if (line_discard_) continue;
        if (line_len_ < kLineMax - 1) {
            line_[line_len_++] = c;
        } else {
            // El final de una línea desbordada no es una respuesta válida.
            line_len_ = 0;
            line_discard_ = true;
        }
    }

    // Tras BUSY no salió ningún byte. Una invitación caducada o sustituida
    // se libera antes del próximo intento, incluso si su backoff aún no venció.
    const auto retry_echo = busy_retry_pending_ ? echoTurn(last_tx_, last_tx_len_, millis()) : EchoTurn::Ready;
    if (busy_retry_pending_ && (retry_echo == EchoTurn::Obsolete ||
        (root_echo_in_flight_ && (!root_beacon_relay_ || relay_echo_len_ ||
         echoExpired(millis(), relay_echo_reference_ms_, last_tx_len_))))) {
        ++tx_dropped_;
        diag::log("DEBUG", "node.mesh", "mesh.beacon_echo_expired", "stage=cad");
        clearInFlight();
    }
    // Se lee primero la UART para resolver cualquier respuesta anterior al reintento.
    if (rx_rearm_ == RxRearm::Idle && !tx_uncertain_ && retry_echo != EchoTurn::Wait &&
        busy_retry_pending_ && last_tx_len_ > 0 &&
        static_cast<int32_t>(millis() - busy_at_ms_) >= 0 &&
        (relay_priority_tx_ ? !independentHold(millis()) && !ackGuardRemaining(millis()) : !queueHeld())) {
        const bool direct_register = last_tx_len_ >= protocol::kHeaderBytes &&
            last_tx_[protocol::kOffFrameType] == protocol::kFrameNodeRegister &&
            last_tx_[protocol::kOffOriginId] == node_id_ && last_tx_[protocol::kOffHopDst] == protocol::kAddrGateway;
        const bool slow_child = slowChildRegister(last_tx_, last_tx_len_);
        if (slow_child && relayRegisterWindow.stale(last_tx_[protocol::kOffHopDst])) {
            notifyTxResult(last_tx_, last_tx_len_, last_sample_ts_, false);
            clearInFlight();
        } else if ((routineOverlapsBeacon(last_tx_, last_tx_len_, millis()) && !relay_ack_len_ &&
                    !relay_sample_.len && !relay_echo_len_ && firstProtocolFrame() == txq_count_) ||
                   (direct_register && slowRegisterAirtime() && !directRegisterFits(last_tx_len_)) ||
            (slow_child && !relayRegisterWindow.permits(last_tx_[protocol::kOffHopDst], millis()))) {
            // El CAD ya devolvió BUSY. El turno aplazado no consume un intento ni activa el plazo de TX.
            busy_at_ms_ = millis() + 250;
        } else {
            busy_retry_pending_ = false;
            busy_at_ms_ = 0;
            if (!firmwareFrameAllowed(last_tx_, last_tx_len_)) {
                notifyTxResult(last_tx_, last_tx_len_, last_sample_ts_, false);
                clearInFlight();
            } else {
                if (slow_child) relayRegisterWindow.close();
                ++busy_tries_;
                in_flight_at_ms_ = millis();
                writePsend(last_tx_, last_tx_len_);
            }
        }
    }

    // Escritura en vuelo que agotó su margen sin TXP2P DONE. Va después de
    // vaciar la UART para no contar como perdida una confirmación que ya
    // estaba en el buffer. Sin DONE no se sabe si el módulo sigue ocupado:
    // se suspende TX hasta recuperar la radio, sin encadenar otros PSEND.
    if (tx_in_flight_ && !busy_retry_pending_ &&
        static_cast<int32_t>(millis() - in_flight_at_ms_) >=
            static_cast<int32_t>(in_flight_guard_ms_)) {
        tx_timeouts_++;
        tx_uncertain_ = true;
        if (!mute_flagged_) {
            mute_flagged_ = true;
            recordMute("tx_completion_timeout");
        }
        const bool has_header = last_tx_len_ >= protocol::kHeaderBytes;
        const unsigned frame_type = has_header ? last_tx_[protocol::kOffFrameType] : 0;
        const unsigned sequence = has_header ?
            uint16_t(last_tx_[protocol::kOffSeqLow]) | (uint16_t(last_tx_[protocol::kOffSeqHigh]) << 8) : 0;
        diag::log("ERROR", "node.radio", "radio.tx_completion_timeout",
                  "elapsed_ms=%lu guard_ms=%lu tx_paused=true queued=%u frame_type=%u seq=%u rf_bytes=%u at_ok_seen=%s",
                  static_cast<unsigned long>(millis() - in_flight_at_ms_),
                  static_cast<unsigned long>(in_flight_guard_ms_), static_cast<unsigned>(txq_count_),
                  frame_type, sequence, static_cast<unsigned>(last_tx_len_), psend_ok_seen_ ? "true" : "false");
        notifyTxResult(last_tx_, last_tx_len_, last_sample_ts_, false);
        clearInFlight();
    }

    // Vencida la ventana de guarda del ACK, sale lo que quedó esperando.
    startNextQueued();

    checkMute();
    checkRxSilence();
}

void LoraP2P::checkRxSilence() {
    if (rx_silent_) return;

    // Sin transmisiones desde la última recepción no hay nada que juzgar: una
    // radio que no habla tampoco recibe ACKs, y el silencio no dice nada del
    // receptor.
    if (tx_psend_ == psend_at_last_rx_) return;

    if (static_cast<int32_t>(millis() - last_rx_ms_) >=
        static_cast<int32_t>(rx_silence_ms_)) {
        rx_silent_ = true;
    }
}

void LoraP2P::checkMute() {
    // Ya señalada: solo la limpia un TXP2P DONE real (handleLine).
    if (mute_flagged_) return;

    // Sin escrituras esperando confirmación no hay nada que juzgar: la cola
    // parada no es un fallo del transmisor.
    if (psend_no_done_ == 0) return;

    // Criterio por acumulación: varias escrituras seguidas sin que ninguna
    // se confirme.
    if (psend_no_done_ >= kMuteThreshold) {
        mute_flagged_ = true;
        recordMute("accumulation");
        return;
    }

    // Criterio por espera: una escritura concreta lleva demasiado tiempo sin
    // su confirmación. Se mide desde que se hizo ESA escritura, no desde la
    // última confirmación que hubo.
    //
    // La diferencia parece de matiz y no lo es. Medir desde la última
    // confirmación convierte "llevo un rato sin hablar" en "mi transmisor está
    // muerto", y desde que el nodo calla a propósito durante las subidas de
    // firmware (main.cpp, bajandoFirmware) pasar medio minuto sin transmitir
    // dejó de ser una anomalía y pasó a ser lo normal. Medido el 1-ago-2026:
    // "mudo por silencio: pendientes=1, 72997 ms desde el ultimo DONE", con la
    // radio perfecta, en mitad de una difusión. El detector se disparaba por
    // el silencio que le habíamos pedido al propio nodo.
    //
    // La resta con cast a int32_t es segura ante el desbordamiento de millis().
    if (static_cast<int32_t>(millis() - oldest_pending_ms_) >=
        static_cast<int32_t>(kMuteTimeoutMs)) {
        mute_flagged_ = true;
        recordMute("timeout");
    }
}

// Cuál de los dos criterios declaró mudo el transmisor, y con qué cuentas.
// El driver no imprime: lo guarda, y lo cuenta quien registra (main.cpp).
void LoraP2P::recordMute(const char* reason) {
    mute_reason_    = reason;
    mute_pend_      = psend_no_done_;
    mute_since_done_ms_ = millis() - oldest_pending_ms_;
}

void LoraP2P::handleLine(const char* line) {
    if (observeBootBanner(line, "poll")) return;
    // El RAK notifica este error de recepción aunque haya un envío pendiente.
    if (strcmp(line, "+EVT:RXP2P RECEIVE ERROR") == 0) {
        rx_discarded_++;
        diag::log("DEBUG", "node.radio", "radio.rx_error", "reason=rak_receive_error discarded=%lu",
                  static_cast<unsigned long>(rx_discarded_));
        return;
    }

    if (handleRxRearmReply(line)) return;
    if (!strcmp(line, "OK")) {
        if (tx_in_flight_ && !busy_retry_pending_ && rx_rearm_ == RxRearm::Idle) psend_ok_seen_ = true;
        return;
    }
    // AT_BUSY_ERROR: el CAD encontró el canal ocupado y NO transmitió la
    // trama (LBT, mac.md §4.3). Programa un reintento rápido de la última
    // trama tras un backoff corto con jitter, hasta kBusyMaxTries. Es
    // independiente del backoff de ACK de main.cpp (que cubre el ACK perdido
    // DESPUÉS de transmitir); aquí la trama nunca salió al aire.
    if (!strcmp(line, "AT_BUSY_ERROR")) {
        if (!tx_in_flight_ || busy_retry_pending_) return;
        // En RUI 4.3.0 el CAD ocupado deja el receptor en standby y conserva
        // la bandera de escucha continua. Se desactiva y rearma antes de otro PSEND.
        rx_rearm_ = RxRearm::Stop;
        busy_events_++;
        // La trama no llegó a salir: esa escritura ya no espera un DONE y no
        // debe contar como silencio del transmisor. El reintento rápido de
        // abajo vuelve a escribir y a contabilizarse.
        if (psend_no_done_ > 0) {
            psend_no_done_--;
            // La que se resuelve es la más antigua, así que el reloj de la
            // espera vuelve a empezar para las que queden.
            oldest_pending_ms_ = millis();
        }
        // Y cuenta como prueba de vida del transmisor, igual que un DONE.
        //
        // Un BUSY significa que el módulo escuchó el canal, lo encontró
        // ocupado y lo dijo: para responder eso tiene que estar despierto y
        // con la radio funcionando, que es justo lo que el detector quiere
        // saber. Sin esto, el criterio por silencio (30 s sin un DONE con
        // envíos en espera) confunde "el canal está ocupado" con "mi
        // transmisor está muerto".
        //
        // Pasó el 1-ago-2026 durante una subida de firmware: el gateway
        // llenaba el aire, el CAD del nodo aplazó 32 envíos, y el nodo
        // reinicializó su radio por creerla muda estando perfectamente bien.
        last_done_ms_ = millis();
        if (last_tx_len_ >= protocol::kHeaderBytes
                && last_tx_[protocol::kOffFrameType] == replacement_radio::kType) {
            clearInFlight();
            return;
        }
        if (last_tx_len_ >= protocol::kHeaderBytes && last_tx_[protocol::kOffFrameType] == protocol::kFrameModbusDebug &&
            last_tx_[protocol::kOffOriginId] == node_id_ && last_tx_[protocol::kOffHopSrc] == node_id_) {
            const uint16_t seq = uint16_t(last_tx_[protocol::kOffSeqLow]) |
                                 (uint16_t(last_tx_[protocol::kOffSeqHigh]) << 8);
            ++tx_dropped_;
            diag::log("DEBUG", "node.modbus", "modbus.debug_tx_skipped", "seq=%u reason=channel_busy", seq);
            clearInFlight();
            return;
        }
        if (last_tx_len_ > 0 && busy_tries_ < kBusyMaxTries) {
            // La trama sigue en vuelo: el reintento rápido de poll() la
            // reescribe, así que la cola no avanza todavía.
            const bool registration = last_tx_len_ >= protocol::kHeaderBytes &&
                (last_tx_[protocol::kOffFrameType] == protocol::kFrameNodeRegister || isRelayEcho(last_tx_, last_tx_len_));
            const uint32_t airtime = registration ? slowRegisterAirtime() : 0;
            const uint32_t delay_ms = airtime ? airtime + (esp_random() % (airtime / 2 + 1))
                                             : kBusyBackoffMs + (esp_random() % (kBusyJitterMs + 1));
            if (relay_register_.in_flight) {
                if (root_beacon_relay_ && !firmware_only_) {
                    relay_register_.in_flight = false;
                    relay_register_.tries = busy_tries_ + 1;
                    relay_register_.retry_at = millis() + delay_ms;
                } else {
                    ++tx_dropped_;
                }
                // BUSY acredita que no hubo emisión. Entre intentos puede salir un control.
                clearInFlight();
            } else {
                busy_retry_pending_ = true;
                busy_at_ms_ = millis() + delay_ms;
            }
        } else {
            // Sin transmisión no se espera un ACK: se comunica el fallo
            // para reintentar la muestra o conservarla en la outbox.
            tx_errors_++;
            if (tx_in_flight_) notifyTxResult(last_tx_, last_tx_len_, last_sample_ts_, false);
            clearInFlight();
        }
        return;
    }

    // TXP2P DONE: la trama salió al aire de verdad. Es el punto de conteo
    // del duty cycle normativo (EN 300 220-1: Ton_cum por transmisor):
    // aquí y solo aquí se acumula el ToA de la última trama enviada. Los
    // intentos abortados por CAD (BUSY, arriba) no ocuparon aire.
    if (strstr(line, "TXP2P DONE") != nullptr) {
        if (!tx_in_flight_ || busy_retry_pending_ || rx_rearm_ != RxRearm::Idle) return;
        if (last_tx_len_ > 0) tx_air_ms_ += airtimeMs(last_tx_len_);
        // Única prueba de que el transmisor está vivo: limpia la sospecha
        // de radio muda y la cuenta de escrituras sin confirmar.
        tx_done_++;
        if (root_beacon_relay_ && isRelayEcho(last_tx_, last_tx_len_) && slowRegisterAirtime()) {
            const uint16_t seq = last_tx_[protocol::kOffSeqLow] | (uint16_t(last_tx_[protocol::kOffSeqHigh]) << 8);
            diag::log("DEBUG", "node.mesh", "mesh.beacon_echo_tx_done", "seq=%u", seq);
        }
        if (isRelayEcho(last_tx_, last_tx_len_) || isForwardedRegister(last_tx_, last_tx_len_)) {
            const uint32_t airtime = slowRegisterAirtime();
            if (airtime) {
                relay_listen_start_ms_ = millis();
                relay_listen_ms_ = kRegisterTickMs + kRegisterCadMarginMs + airtime;
                // El hijo puede esperar el WELCOME tras cualquier parte de una
                // ronda repetida. Se conserva la escucha hasta el final de la
                // parte siguiente en el trayecto de un relé hasta el gateway.
                if (isForwardedRegister(last_tx_, last_tx_len_) &&
                    last_tx_[protocol::kOffHopDst] == protocol::kAddrGateway) {
                    const size_t welcome_bytes = 5 + (sec_enabled_ ? protocol::kSecOverhead : protocol::kOverhead);
                    relay_listen_ms_ += protocol::kRegisterForwardMarginMs +
                                        2 * (protocol::kGatewayReplyMarginMs + airtimeMs(welcome_bytes));
                }
            }
        }
        last_done_ms_  = millis();
        psend_no_done_ = 0;
        mute_flagged_  = false;
        notifyTxResult(last_tx_, last_tx_len_, last_sample_ts_, true);
        if (lastTxIsRawReady()) {
            raw_ready_done_ms_ = last_done_ms_;
            raw_listening_ = true;
            holdQueue(protocol::kRawListenMs);
        }
        if (last_tx_len_ >= protocol::kHeaderBytes && last_tx_[protocol::kOffFrameType] == protocol::kFrameModbusRawResult) {
            const uint16_t seq = static_cast<uint16_t>(last_tx_[protocol::kOffSeqLow]) |
                                 (static_cast<uint16_t>(last_tx_[protocol::kOffSeqHigh]) << 8);
            diag::log("INFO", "node.radio", "raw.response_tx_done", "seq=%u", seq);
        }
        clearInFlight();
        return;
    }

    // Otros errores asíncronos del módulo (AT_PARAM_ERROR, ...).
    if (strncmp(line, "+EVT:", 5) != 0 && strstr(line, "ERROR") != nullptr) {
        tx_errors_++;
        if (tx_in_flight_) notifyTxResult(last_tx_, last_tx_len_, last_sample_ts_, false);
        // El módulo respondió: la escritura queda resuelta, aunque sea con
        // error, y deja de contar como pendiente de confirmación.
        if (psend_no_done_ > 0) {
            psend_no_done_--;
            oldest_pending_ms_ = millis();
        }
        clearInFlight();
        return;
    }

    // Formato del evento: +EVT:RXP2P:<rssi>:<snr>:<HEXPAYLOAD>
    const char* evt = strstr(line, "+EVT:RXP2P:");
    if (evt == nullptr) {
        return;  // otras líneas (OK de comandos, TXP2P DONE, etc.)
    }
    evt += strlen("+EVT:RXP2P:");

    char* end = nullptr;
    const long rssi = strtol(evt, &end, 10);
    if (end == nullptr || *end != ':') { rx_discarded_++; return; }
    const long snr = strtol(end + 1, &end, 10);
    if (end == nullptr || *end != ':') { rx_discarded_++; return; }
    const char* hex = end + 1;

    // Hex a binario, sin pasar por String (preserva bytes 0x00).
    uint8_t raw[protocol::kOverhead + protocol::kMaxPayload];
    size_t  raw_len = 0;
    for (const char* p = hex; p[0] != '\0' && p[0] != ' '; p += 2) {
        if (p[1] == '\0') { rx_discarded_++; return; }  // longitud impar
        const int b = hexPair(p[0], p[1]);
        if (b < 0) { rx_discarded_++; return; }
        if (raw_len >= sizeof(raw)) { rx_discarded_++; return; }
        raw[raw_len++] = static_cast<uint8_t>(b);
    }

    const uint32_t valid_before = rx_valid_;
    const uint32_t discarded_before = rx_discarded_;
    const char* outcome = handleRawFrame(raw, raw_len, static_cast<int16_t>(rssi), static_cast<int8_t>(snr));
    if (raw_len >= protocol::kHeaderBytes && raw[protocol::kOffFrameType] == protocol::kFrameModbusRaw &&
        raw[protocol::kOffHopDst] == node_id_) {
        const uint16_t seq = static_cast<uint16_t>(raw[protocol::kOffSeqLow]) |
                             (static_cast<uint16_t>(raw[protocol::kOffSeqHigh]) << 8);
        diag::log("INFO", "node.radio", "raw.radio_rx", "seq=%u bytes=%u rssi=%ld snr=%ld admitted=%u discarded=%u outcome=%s",
                  seq, static_cast<unsigned>(raw_len), rssi, snr,
                  static_cast<unsigned>(rx_valid_ != valid_before), static_cast<unsigned>(rx_discarded_ != discarded_before), outcome);
    } else if (raw_len >= protocol::kHeaderBytes && raw[protocol::kOffFrameType] == protocol::kFrameAck &&
               raw[protocol::kOffNetworkId] == network_id_ && raw[protocol::kOffOriginId] == protocol::kAddrGateway &&
               raw[protocol::kOffHopDst] == node_id_ && raw[protocol::kOffDestId] == node_id_) {
        const uint16_t seq = static_cast<uint16_t>(raw[protocol::kOffSeqLow]) |
                             (static_cast<uint16_t>(raw[protocol::kOffSeqHigh]) << 8);
        diag::log("DEBUG", "node.radio", "radio.ack_rx", "gateway_seq=%u bytes=%u rssi=%ld snr=%ld outcome=%s",
                  seq, static_cast<unsigned>(raw_len), rssi, snr, outcome);
    }
}

const char* LoraP2P::handleRawFrame(const uint8_t* buf, size_t len, int16_t rssi, int8_t snr) {
    using namespace protocol;

    // Validación según frame-format.md §10 y §14.6 (el orden importa).
    // 1. network_id ajeno: descarte silencioso, ni siquiera cuenta como
    //    descarte para no ensuciar diagnóstico con tráfico de otra red.
    // 2-4. Longitudes y CRC (con security ON la igualdad incluye el sobre).
    // 5. Major del schema.
    const size_t min_len = sec_enabled_ ? kSecOverhead : kOverhead;
    if (len < min_len) { rx_discarded_++; return "frame_too_short"; }
    if (buf[kOffNetworkId] != network_id_) { return "foreign_network"; }

    const uint8_t payload_length = buf[kOffPayloadLen];
    const uint8_t frame_type = buf[kOffFrameType];
    const bool recovery = frame_type == gateway_recovery_radio::kType;
    auto* recovery_cipher = recovery ? gatewayRecoveryCipher() : nullptr;
    const bool operative_invitation = recovery && sec_enabled_ && ccm_ready_ && !firmware_only_ && !replacement_candidate_
        && payload_length == gateway_recovery_radio::kHeaderBytes + gateway_recovery_radio::kInvitationBytes
        && buf[kOffOriginId] == kAddrGateway && buf[kOffHopDst] == kAddrBroadcast && buf[kOffDestId] == kAddrBroadcast
        && !gateway_recovery_radio::present(buf + kOffDestUid, gateway_recovery_radio::kUidBytes);
    if (recovery && ((!recovery_cipher && !operative_invitation) || payload_length > kMaxPayloadSecure))
        return "gateway_recovery_disabled";
    const bool replacement = frame_type == replacement_radio::kType || replacement_candidate_;
    if (replacement && (!replacementConfigured() || firmware_only_
            || payload_length > kMaxPayloadSecure
            || (frame_type != replacement_radio::kType && frame_type != kFrameBeacon))) {
        return "replacement_frame_disabled";
    }

    const size_t crc_input_len = (sec_enabled_ || recovery)
        ? kHeaderBytes + kSecTsBytes + payload_length + kMicBytes
        : kHeaderBytes + payload_length;
    if (len != crc_input_len + kCrcBytes) {
        rx_discarded_++;
        return "length_mismatch";
    }

    const uint16_t crc_calc = crc16(buf, crc_input_len);
    const uint16_t crc_recv = static_cast<uint16_t>(buf[crc_input_len]) |
                              (static_cast<uint16_t>(buf[crc_input_len + 1]) << 8);
    if (crc_calc != crc_recv) { rx_discarded_++; return "invalid_crc"; }

    if (buf[kOffSchema] != kSchemaVersion) {
        rx_discarded_++;
        return "invalid_schema";
    }

    // 6. Tráfico ajeno legítimo de la misma red: no es para este nodo.
    const uint8_t hop_dst = buf[kOffHopDst];
    

    // 7 (v2.2, spec §14.6): verificar MIC y descifrar. También lo hace el
    // relay (necesita el plaintext para re-cifrar el salto siguiente, y de
    // paso no gasta aire en tramas falsificadas). Descarte silencioso con
    // contador: jamás se responde con un ACK de error (sin oráculo).
    uint8_t  plain[kMaxPayload];
    uint32_t sec_ts = 0;
    if (sec_enabled_ || recovery) {
        auto* cipher = recovery ? recovery_cipher : (ccm_ready_ ? &ccm_ : nullptr);
        if (!cipher && !operative_invitation) { rx_discarded_++; return "cipher_unavailable"; }
        std::memcpy(&sec_ts, &buf[kOffSecTs], sizeof(sec_ts));

        uint8_t nonce[kNonceBytes];
        uint8_t aad[kHeaderBytes + kSecTsBytes];
        buildNonce(nonce, buf, sec_ts);
        buildAad(aad, buf, sec_ts);

        const auto verify = [&](mbedtls_ccm_context* key) {
            return mbedtls_ccm_auth_decrypt(key, payload_length, nonce, kNonceBytes, aad, sizeof(aad),
                &buf[kOffSecPayload], plain, &buf[kOffSecPayload + payload_length], kMicBytes) == 0;
        };
        bool authenticated = cipher && verify(cipher);
        if (!authenticated && operative_invitation && cipher != &ccm_) {
            cipher = &ccm_;
            authenticated = verify(cipher);
        }
        if (!authenticated) {
            rx_mic_fail_++;
            rx_discarded_++;
            return "invalid_mic";
        }

        // El tráfico provisional nunca debe pasar por las tablas de identidad operativas.
        if (recovery) return receiveGatewayRecoveryFrame(buf, plain, sec_ts, rssi, snr, operative_invitation && cipher == &ccm_);
        if (replacement) return receiveReplacementFrame(buf, plain, sec_ts, rssi, snr);

        // 8 (v2.2, spec §14.5): frescura de las tramas de control, solo
        // cuando este nodo es su CONSUMIDOR (los relays quedan exentos;
        // el BEACON es broadcast: todo receptor lo consume). Se omite si
        // falta cualquiera de las dos horas: reloj propio sin sincronizar
        // o sec_ts en rango de salt (emisor sin hora).
        const uint8_t ft = buf[kOffFrameType];
        const bool control =
            ft == kFrameAck || ft == kFrameWelcome ||
            ft == kFrameBeacon || ft == kFrameSnOffer || ft == kFrameSnRouteOffer;
        const bool consumer =
            ft == kFrameBeacon || buf[kOffDestId] == node_id_;
        if (control && consumer && nodeclock::synced() &&
            sec_ts >= kSecSaltMax) {
            const uint32_t now = nodeclock::epochNow();
            const uint32_t delta = now >= sec_ts ? now - sec_ts : sec_ts - now;
            if (delta > kSecFreshnessWindowS) {
                rx_stale_++;

                // Salida del encierro por reloj desfasado (§14.5). El beacon
                // rancio se cuenta, y pasados kStaleBeaconResync seguidos se
                // deja entrar: es la única trama que puede corregir la hora, y
                // descartarla siempre convierte un reloj desfasado en un nodo
                // sordo permanente. El razonamiento largo, en protocol.h.
                if (ft == kFrameBeacon) {
                    if (stale_beacons_ < 0xFF) stale_beacons_++;
                    if (stale_beacons_ >= kStaleBeaconResync) {
                        rx_resync_++;
                        // No se toca el reloj aquí: la trama sigue su camino
                        // al ring y la pone en hora quien ya lo hacía, el
                        // consumidor del beacon. Esto solo levanta el veto.
                    } else {
                        rx_discarded_++;
                        return "stale_control_frame";
                    }
                } else {
                    rx_discarded_++;
                    return "stale_control_frame";
                }
            }
        }
    } else if (replacement) {
        return receiveReplacementFrame(buf, buf + kOffPayload, 0, rssi, snr);
    }

    uint32_t origin_boot=0,tx_boot=0;
    memcpy(&origin_boot,buf+kOffOriginBoot,4); memcpy(&tx_boot,buf+kOffTxBoot,4);
    const bool sender_ok=deviceid::observe(buf[kOffHopSrc],buf+kOffTxUid,tx_boot);
    const bool origin_ok=deviceid::observe(buf[kOffOriginId],buf+kOffOriginUid,origin_boot);
    if (!sender_ok || !origin_ok || deviceid::blocked(node_id_)) { rx_discarded_++; return "identity_rejected"; }
    if (sec_enabled_ || registerParentProgress.bound()) {
        // Dos tramas pueden actualizar la misma dirección antes de que el bucle consuma la primera.
        registerParentProgress.checkIdentity(buf[kOffHopSrc], buf+kOffTxUid, tx_boot);
        registerParentProgress.checkIdentity(buf[kOffOriginId], buf+kOffOriginUid, origin_boot);
    }
    if (directRegisterContention() && hop_dst == kAddrGateway && buf[kOffDestId] == kAddrGateway &&
        buf[kOffFrameType] == kFrameNodeRegister && payload_length > 2 &&
        buf[kOffOriginId] != node_id_ && buf[kOffOriginId] == buf[kOffHopSrc] &&
        origin_boot == tx_boot && !memcmp(buf + kOffOriginUid, buf + kOffTxUid, 6)) {
        const uint8_t* part = sec_enabled_ ? plain : buf + kOffPayload;
        if (part[0] < part[1]) direct_register_window_.noteContender(millis());
    }
    if (hop_dst!=kAddrBroadcast && hop_dst!=node_id_) return "other_hop";
    const auto own=deviceid::own();
    if (buf[kOffDestId]==node_id_ && memcmp(buf+kOffDestUid,own.uid,6)) { rx_discarded_++; return "destination_uid_mismatch"; }

    if (buf[kOffFrameType] == kFrameBeacon && buf[kOffOriginId] == kAddrGateway &&
        buf[kOffHopSrc] == kAddrGateway && buf[kOffDestId] == kAddrBroadcast && payload_length == 7 &&
        tx_boot == origin_boot && !memcmp(buf + kOffOriginUid, buf + kOffTxUid, 6) && slowRegisterAirtime()) {
        const uint8_t* body = sec_enabled_ ? plain : buf + kOffPayload;
        if (body[0] == 0 && body[1] == 0) {
            const uint16_t seq = uint16_t(buf[kOffSeqLow]) | (uint16_t(buf[kOffSeqHigh]) << 8);
            direct_register_window_.observe(origin_boot, seq, millis());
        }
    }

    if (ring_count_ >= kRxRing) {
        // Ring lleno: descarta la más antigua (el llamante va lento).
        ring_head_ = (ring_head_ + 1) % kRxRing;
        ring_count_--;
        rx_discarded_++;
    }

    RxFrame& f = ring_[(ring_head_ + ring_count_) % kRxRing];
    fillRxFrame(f, buf, sec_enabled_ ? plain : buf + kOffPayload, sec_ts, rssi, snr);

    ring_count_++;
    rx_valid_++;

    // Cualquier trama admitida prueba que el reloj cuadra con el de quien la
    // envió, así que la cuenta de beacons rancios vuelve a cero: el umbral
    // exige que sean SEGUIDOS y sin nada válido por medio.
    stale_beacons_ = 0;

    // Prueba de que el receptor sigue vivo: reabre la ventana del detector
    // de silencio de RX (fase 2).
    last_rx_ms_       = millis();
    psend_at_last_rx_ = tx_psend_;
    rx_silent_        = false;
    return "admitted";
}

void LoraP2P::fillRxFrame(RxFrame& f, const uint8_t* header, const uint8_t* payload,
                          uint32_t sec_ts, int16_t rssi, int8_t snr) {
    using namespace protocol;
    memcpy(f.identity.uid, header + kOffOriginUid, 6);
    memcpy(f.identity.catalog, header + kOffCatalog, 8);
    memcpy(&f.identity.boot, header + kOffOriginBoot, 4);
    memcpy(f.dest_uid, header + kOffDestUid, 6);
    memcpy(f.tx_uid, header + kOffTxUid, 6);
    memcpy(&f.tx_boot, header + kOffTxBoot, 4);
    f.tx_counter = uint32_t(header[kOffTxCounter]) | (uint32_t(header[kOffTxCounter + 1]) << 8)
        | (uint32_t(header[kOffTxCounter + 2]) << 16);
    f.received_ms = millis();
    f.gateway_recovery_operational = false;
    f.network_id = header[kOffNetworkId];
    f.hop_src = header[kOffHopSrc];
    f.hop_dst = header[kOffHopDst];
    f.origin_id = header[kOffOriginId];
    f.dest_id = header[kOffDestId];
    f.seq = uint16_t(header[kOffSeqLow]) | (uint16_t(header[kOffSeqHigh]) << 8);
    f.frame_type = header[kOffFrameType];
    f.ttl = header[kOffTtl];
    f.payload_length = header[kOffPayloadLen];
    f.sec_ts = sec_ts;
    memcpy(f.payload, payload, f.payload_length);
    f.rssi = rssi;
    f.snr = snr;
}

bool LoraP2P::replacementConfigured() const {
    return replacement_radio::nonzero(replacement_gateway_uid_, replacement_radio::kUidBytes);
}

bool LoraP2P::configureReplacementTransport(const uint8_t* gateway_uid, bool candidate) {
    using namespace replacement_radio;
    // Un candidato comienza la prueba con la cola y la radio libres.
    if (!gateway_uid || !nonzero(gateway_uid, kUidBytes)
            || ((candidate || replacement_candidate_) && (tx_in_flight_ || txQueued()))) return false;
    memcpy(replacement_gateway_uid_, gateway_uid, kUidBytes);
    replacement_candidate_ = candidate;
    replacement_parent_ = kRoot;
    memcpy(replacement_parent_uid_, gateway_uid, kUidBytes);
    replacement_parent_boot_ = 0;
    replacement_beacon_pending_ = false;
    replacement_head_ = 0;
    replacement_count_ = 0;
    return true;
}

bool LoraP2P::replacementPeer(uint8_t address, const uint8_t* uid, uint32_t boot) const {
    using namespace replacement_radio;
    if (address == kRoot) return memcmp(uid, replacement_gateway_uid_, kUidBytes) == 0;
    if (!activeAddress(address)) return false;
    if (replacement_candidate_) {
        return address == replacement_parent_ && boot == replacement_parent_boot_
            && memcmp(uid, replacement_parent_uid_, kUidBytes) == 0;
    }
    deviceid::Stamp peer;
    return deviceid::peer(address, peer) && peer.boot == boot && memcmp(peer.uid, uid, kUidBytes) == 0;
}

bool LoraP2P::replacementBeacon(const RxFrame& f) const {
    using namespace replacement_radio;
    if (!replacement_candidate_ || f.frame_type != protocol::kFrameBeacon || f.network_id != network_id_
            || f.payload_length != 7 || f.origin_id != kRoot || f.dest_id != kVirtual || f.hop_dst != kVirtual
            || f.identity.boot == 0 || f.tx_boot == 0 || f.tx_counter == 0 || f.hop_src == kVirtual
            || !nonzero(f.tx_uid, kUidBytes) || nonzero(f.dest_uid, kUidBytes)
            || memcmp(f.identity.uid, replacement_gateway_uid_, kUidBytes) != 0) return false;
    if (f.hop_src == kRoot) {
        return f.payload[0] == 0 && f.payload[1] == 0 && f.tx_boot == f.identity.boot
            && memcmp(f.tx_uid, f.identity.uid, kUidBytes) == 0;
    }
    return f.hop_src != node_id_ && f.payload[0] > 0
        && memcmp(f.tx_uid, f.identity.uid, kUidBytes) != 0;
}

bool LoraP2P::selectReplacementParent(const RxFrame& beacon) {
    using namespace replacement_radio;
    if (!replacementBeacon(beacon)) return false;
    replacement_parent_ = beacon.hop_src;
    memcpy(replacement_parent_uid_, beacon.tx_uid, kUidBytes);
    replacement_parent_boot_ = beacon.tx_boot;
    return true;
}

bool LoraP2P::replacementFrameForUs(const RxFrame& f) const {
    using namespace replacement_radio;
    if (f.frame_type != kType || f.network_id != network_id_ || f.ttl == 0 || f.ttl == kRoot
            || f.identity.boot == 0 || f.tx_boot == 0 || f.tx_counter == 0
            || !nonzero(f.identity.uid, kUidBytes) || !nonzero(f.tx_uid, kUidBytes)) return false;
    if (replacement_candidate_ ? f.hop_dst != kVirtual : f.hop_dst != node_id_) return false;
    const auto phase = decodePayload(f.payload, f.payload_length);

    if (candidateUplink(phase) || phase == Phase::RelayChallenge) {
        if (replacement_candidate_ || f.hop_src == node_id_ || f.dest_id != kRoot
                || memcmp(f.dest_uid, replacement_gateway_uid_, kUidBytes) != 0
                || memcmp(f.identity.uid, replacement_gateway_uid_, kUidBytes) == 0) return false;
        if (candidateUplink(phase)) {
            if (f.origin_id != kVirtual) return false;
            if (f.hop_src == kVirtual) {
                return f.tx_boot == f.identity.boot && memcmp(f.tx_uid, f.identity.uid, kUidBytes) == 0;
            }
            return activeAddress(f.hop_src) && replacementPeer(f.hop_src, f.tx_uid, f.tx_boot)
                && memcmp(f.tx_uid, f.identity.uid, kUidBytes) != 0;
        }
        if (!activeAddress(f.origin_id) || f.origin_id == node_id_ || !activeAddress(f.hop_src)
                || !replacementPeer(f.hop_src, f.tx_uid, f.tx_boot)
                || !replacementPeer(f.origin_id, f.identity.uid, f.identity.boot)) return false;
        const bool same_uid = memcmp(f.tx_uid, f.identity.uid, kUidBytes) == 0;
        return f.hop_src == f.origin_id ? same_uid && f.tx_boot == f.identity.boot : !same_uid;
    }

    if ((!candidateDownlink(phase) && phase != Phase::RelayAdmission) || f.origin_id != kRoot
            || memcmp(f.identity.uid, replacement_gateway_uid_, kUidBytes) != 0
            || !replacementPeer(f.hop_src, f.tx_uid, f.tx_boot)
            || (f.hop_src == kRoot && f.tx_boot != f.identity.boot)
            || (replacement_candidate_ && f.hop_src != replacement_parent_)) return false;
    if (candidateDownlink(phase)) return f.dest_id == kVirtual && !nonzero(f.dest_uid, kUidBytes);
    if (replacement_candidate_ || !activeAddress(f.dest_id) || !nonzero(f.dest_uid, kUidBytes)) return false;
    const auto own = deviceid::own();
    return f.dest_id != node_id_ || memcmp(f.dest_uid, own.uid, kUidBytes) == 0;
}

const char* LoraP2P::receiveReplacementFrame(const uint8_t* header, const uint8_t* payload,
                                           uint32_t sec_ts, int16_t rssi, int8_t snr) {
    if (header[protocol::kOffFrameType] == protocol::kFrameBeacon) {
        RxFrame beacon{};
        fillRxFrame(beacon, header, payload, sec_ts, rssi, snr);
        if (!replacementBeacon(beacon)) return "replacement_beacon_rejected";
        replacement_beacon_ = beacon;
        replacement_beacon_pending_ = true;
        return "replacement_beacon";
    }
    if (replacement_count_ == kReplacementRxRing) return "replacement_queue_full";
    auto& frame = replacement_rx_[(replacement_head_ + replacement_count_) % kReplacementRxRing];
    fillRxFrame(frame, header, payload, sec_ts, rssi, snr);
    if (!replacementFrameForUs(frame)) return "replacement_frame_rejected";
    ++replacement_count_;
    return "replacement_frame";
}

bool LoraP2P::readReplacementFrame(RxFrame& out) {
    if (replacement_count_ != 0) {
        out = replacement_rx_[replacement_head_];
        replacement_head_ = (replacement_head_ + 1) % kReplacementRxRing;
        --replacement_count_;
        return true;
    }
    if (!replacement_beacon_pending_) return false;
    out = replacement_beacon_;
    replacement_beacon_pending_ = false;
    return true;
}

LoraP2P::Status LoraP2P::sendReplacementFrame(uint8_t hop_dst, uint16_t seq, const uint8_t* payload, uint8_t length) {
    using namespace replacement_radio;
    if (!initialized_) return Status::NOT_INITIALIZED;
    const auto phase = decodePayload(payload, length);
    if (hop_dst == kVirtual || hop_dst == node_id_
            || (replacement_candidate_ ? !candidateUplink(phase) || hop_dst != replacement_parent_
                                       : phase != Phase::RelayChallenge)) return Status::INVALID_ARGS;
    const auto origin = replacement_candidate_ ? kVirtual : node_id_;
    const uint32_t epoch = nodeclock::epochNow();
    return buildAndSend(hop_dst, origin, kRoot, seq, kType, ttl_, payload, length, epoch ? epoch : 1,
                        nullptr, nullptr, true);
}

LoraP2P::Status LoraP2P::forwardReplacementFrame(const RxFrame& frame, uint8_t hop_dst) {
    using namespace replacement_radio;
    if (!initialized_) return Status::NOT_INITIALIZED;
    if (replacement_candidate_ || !replacementFrameForUs(frame) || frame.ttl <= 1
            || hop_dst == node_id_ || hop_dst == frame.hop_src) return Status::INVALID_ARGS;
    const auto phase = decodePayload(frame.payload, frame.payload_length);
    if (candidateDownlink(phase) ? hop_dst == kRoot
            : hop_dst == kVirtual || (phase == Phase::RelayAdmission
                                     && (hop_dst == kRoot || frame.dest_id == node_id_))) {
        return Status::INVALID_ARGS;
    }
    return buildAndSend(hop_dst, frame.origin_id, frame.dest_id, frame.seq, kType, frame.ttl - 1,
                        frame.payload, frame.payload_length, frame.sec_ts, &frame, nullptr, true);
}

mbedtls_ccm_context* LoraP2P::gatewayRecoveryCipher() {
    if (firmware_only_ || replacement_candidate_) return nullptr;
    if (gateway_recovery_ccm_ready_)
        return gateway_recovery_key_scope_.active(millis()) ? &gateway_recovery_ccm_ : nullptr;
    if (gateway_recovery_key_scope_.generation) return nullptr;
    return sec_enabled_ && ccm_ready_ ? &ccm_ : nullptr;
}

bool LoraP2P::setGatewayRecoveryKey(const uint8_t* key, const GatewayRecoveryKeyScope& scope) {
    mbedtls_ccm_init(&gateway_recovery_ccm_);
    gateway_recovery_ccm_ready_ = mbedtls_ccm_setkey(&gateway_recovery_ccm_, MBEDTLS_CIPHER_ID_AES,
                                                  key, protocol::kKeyBytes * 8) == 0;
    if (!gateway_recovery_ccm_ready_) {
        mbedtls_ccm_free(&gateway_recovery_ccm_);
        return false;
    }
    gateway_recovery_key_scope_ = scope;
    return true;
}

bool LoraP2P::retainGatewayRecoveryKey() {
    const auto& route = gateway_recovery_route_;
    if (!route.active(millis()) || !gatewayRecoveryCipher()) return false;
    if (gateway_recovery_ccm_ready_) return true;
    return setGatewayRecoveryKey(sec_key_, {route.invitation.operation, route.invitation.generation, route.expires_ms});
}

bool LoraP2P::restoreGatewayRecoveryKey(const uint8_t* key, const gateway_recovery_radio::Operation& operation,
                                       uint32_t generation, uint32_t expires_ms) {
    const uint32_t remaining = expires_ms - millis();
    if (!key || !generation || !gateway_recovery_radio::present(operation.data(), operation.size())
            || !remaining || remaining > gateway_recovery_radio::kLifetimeMs
            || gateway_recovery_ccm_ready_ || gateway_recovery_route_.upstream || !gatewayRecoveryCipher()) return false;
    // Hasta verificar otra invitación solo se conserva el cifrador dentro del alcance recuperado.
    return setGatewayRecoveryKey(key, {operation, generation, expires_ms});
}

bool LoraP2P::rearmGatewayRecoveryRelay(const uint8_t* previous_key, const RxFrame& verified_invitation, uint32_t expires_ms) {
    using namespace gateway_recovery_radio;
    const uint32_t now = millis();
    const uint32_t remaining = expires_ms - now;
    auto& route = gateway_recovery_route_;
    auto& scope = gateway_recovery_key_scope_;
    Invitation invitation;
    if (!previous_key || !sec_enabled_ || !ccm_ready_ || !memcmp(previous_key, sec_key_, protocol::kKeyBytes)
            || !remaining || remaining > kLifetimeMs || !verified_invitation.gateway_recovery_operational
            || !gatewayRecoveryFrameForUs(verified_invitation)
            || !decodeInvitation(verified_invitation.payload, verified_invitation.payload_length, invitation)
            || (scope.generation && (scope.operation != invitation.operation || scope.generation != invitation.generation)))
        return false;
    const bool preserve_route = route.active(now);
    if (preserve_route && (!sameRecoveryScope(invitation, route.invitation)
            || verified_invitation.identity.boot < route.root_boot
            || verified_invitation.identity.boot < route.operational_root_boot
            || invitation.issued_at < route.operational_issued_at)) return false;

    if (!preserve_route && route.upstream) clearGatewayRecoveryTransport();
    const GatewayRecoveryKeyScope renewed{invitation.operation, invitation.generation, expires_ms};
    if (gateway_recovery_ccm_ready_ && scope.active(now)) scope = renewed;
    else {
        if (gateway_recovery_ccm_ready_) mbedtls_ccm_free(&gateway_recovery_ccm_);
        if (!setGatewayRecoveryKey(previous_key, renewed)) return false;
    }
    if (preserve_route) route.expires_ms = expires_ms;
    else bindGatewayRecoveryRoute(verified_invitation, invitation, expires_ms);
    if (route.operational_root_boot != verified_invitation.identity.boot) route.operational_forwarded = false;
    route.operational_root_boot = verified_invitation.identity.boot;
    route.operational_tx_boot = verified_invitation.tx_boot;
    route.operational_issued_at = invitation.issued_at;
    route.operational_counter = verified_invitation.tx_counter;
    route.operational_approved_seq = verified_invitation.seq;
    std::copy_n(verified_invitation.tx_uid, kUidBytes, route.operational_tx_uid.begin());
    return true;
}

void LoraP2P::clearGatewayRecoveryTransport() {
    using namespace protocol;
    gateway_recovery_route_ = {};
    gateway_recovery_key_scope_.expires_ms = 0;
    std::fill(gateway_recovery_children_.begin(), gateway_recovery_children_.end(), RecoveryChild{});
    gateway_recovery_head_ = 0;
    gateway_recovery_count_ = 0;
    if (gateway_recovery_ccm_ready_) {
        mbedtls_ccm_free(&gateway_recovery_ccm_);
        gateway_recovery_ccm_ready_ = false;
    }
    size_t kept = 0;
    for (size_t index = 0; index < txq_count_; ++index) {
        const auto& slot = txq_[(txq_head_ + index) % kTxQueue];
        if (slot.len >= kHeaderBytes && slot.buf[kOffFrameType] == gateway_recovery_radio::kType) continue;
        if (kept != index) txq_[(txq_head_ + kept) % kTxQueue] = slot;
        ++kept;
    }
    txq_count_ = kept;
    if (busy_retry_pending_ && last_tx_len_ >= kHeaderBytes
            && last_tx_[kOffFrameType] == gateway_recovery_radio::kType) releaseInFlight();
}

bool LoraP2P::gatewayRecoveryInvitationFromUpstream(const RxFrame& frame,
                                                    const gateway_recovery_radio::Invitation& invitation) const {
    const auto& route = gateway_recovery_route_;
    return !route.active(millis()) || (frame.hop_src == route.upstream
        && !memcmp(frame.tx_uid, route.upstream_uid.data(), gateway_recovery_radio::kUidBytes)
        && frame.tx_boot >= route.upstream_boot && frame.identity.boot >= route.root_boot
        && sameRecoveryScope(invitation, route.invitation));
}

void LoraP2P::bindGatewayRecoveryRoute(const RxFrame& frame, const gateway_recovery_radio::Invitation& invitation,
                                        uint32_t expires_ms) {
    auto& route = gateway_recovery_route_;
    route.invitation = invitation;
    route.expires_ms = expires_ms;
    route.root_boot = frame.identity.boot;
    route.upstream_boot = frame.tx_boot;
    std::copy_n(frame.tx_uid, gateway_recovery_radio::kUidBytes, route.upstream_uid.begin());
    route.upstream = frame.hop_src;
}

bool LoraP2P::gatewayRecoveryFrameForUs(const RxFrame& frame) const {
    using namespace gateway_recovery_radio;
    using protocol::kAddrBroadcast;
    using protocol::kAddrGateway;
    if (frame.frame_type != kType || frame.network_id != network_id_ || !frame.ttl || frame.ttl > 15
            || node_id_ == kAddrBroadcast || node_id_ == kAddrGateway || firmware_only_ || replacement_candidate_
            || !frame.origin_id || !frame.hop_src || frame.hop_src == node_id_ || frame.origin_id == node_id_
            || !frame.tx_boot || !frame.tx_counter || !frame.identity.boot || !present(frame.tx_uid, kUidBytes)
            || !present(frame.identity.uid, kUidBytes)) return false;
    if (frame.hop_src == frame.origin_id && (frame.tx_boot != frame.identity.boot
            || memcmp(frame.tx_uid, frame.identity.uid, kUidBytes))) return false;

    const auto& route = gateway_recovery_route_;
    const bool active = route.active(millis());
    const bool same_upstream = active && frame.hop_src == route.upstream
        && !memcmp(frame.tx_uid, route.upstream_uid.data(), kUidBytes);
    const bool from_upstream = same_upstream && frame.tx_boot == route.upstream_boot;
    const bool from_root = from_upstream && frame.origin_id == kAddrGateway && frame.identity.boot == route.root_boot
        && !memcmp(frame.identity.uid, route.invitation.replacement.data(), kUidBytes);
    const auto phase = decodePayload(frame.payload, frame.payload_length);
    if (phase == Phase::Invitation) {
        Invitation invitation;
        if (frame.origin_id != kAddrGateway || frame.hop_dst != kAddrBroadcast || frame.dest_id != kAddrBroadcast
                || present(frame.dest_uid, kUidBytes) || !decodeInvitation(frame.payload, frame.payload_length, invitation)
                || memcmp(frame.identity.uid, invitation.replacement.data(), kUidBytes)) return false;
        if (frame.gateway_recovery_operational) return true;
        const auto& scope = gateway_recovery_key_scope_;
        return (!gateway_recovery_ccm_ready_ || (invitation.operation == scope.operation && invitation.generation == scope.generation))
            && gatewayRecoveryInvitationFromUpstream(frame, invitation);
    }
    if (phase == Phase::Invalid || frame.gateway_recovery_operational || !active || frame.hop_dst != node_id_
            || memcmp(frame.payload + 2, route.invitation.operation.data(), kOperationBytes)) return false;
    const auto* body = frame.payload + kHeaderBytes;
    if (phase == Phase::Challenge) {
        return frame.origin_id != kAddrGateway && frame.hop_src != kAddrGateway && frame.hop_src != route.upstream
            && frame.dest_id == kAddrGateway && !memcmp(frame.dest_uid, route.invitation.replacement.data(), kUidBytes)
            && !memcmp(body, route.invitation.previous.data(), kUidBytes)
            && read32(body + kUidBytes) < route.invitation.generation;
    }
    if (!from_root || frame.dest_id == kAddrBroadcast || frame.dest_id == kAddrGateway) return false;
    const bool local = frame.dest_id == node_id_;
    const auto own = deviceid::own();
    const auto& child = gateway_recovery_children_[frame.dest_id - 1];
    const auto* expected_uid = local ? own.uid : child.uid.data();
    const uint32_t expected_boot = local ? own.boot : child.boot;
    if ((local ? !route.own_challenge_sent : !child.hop) || memcmp(frame.dest_uid, expected_uid, kUidBytes)) return false;
    return phase == Phase::Envelope || (body[7] == frame.dest_id && !memcmp(body + 8, expected_uid, kUidBytes)
        && !memcmp(body + 1, route.invitation.deployment.data(), kUidBytes)
        && !memcmp(body + 14, route.invitation.previous.data(), kUidBytes)
        && !memcmp(body + 20, route.invitation.replacement.data(), kUidBytes)
        && read32(body + 46) == route.invitation.generation && read32(body + 50) == expected_boot);
}

const char* LoraP2P::receiveGatewayRecoveryFrame(const uint8_t* header, const uint8_t* payload, uint32_t sec_ts,
                                                int16_t rssi, int8_t snr, bool operational) {
    if (gateway_recovery_count_ == kGatewayRecoveryRxRing) return "gateway_recovery_queue_full";
    auto& frame = gateway_recovery_rx_[(gateway_recovery_head_ + gateway_recovery_count_) % kGatewayRecoveryRxRing];
    fillRxFrame(frame, header, payload, sec_ts, rssi, snr);
    frame.gateway_recovery_operational = operational;
    if (!gatewayRecoveryFrameForUs(frame)) return "gateway_recovery_rejected";
    ++gateway_recovery_count_;
    return "gateway_recovery_frame";
}

bool LoraP2P::readGatewayRecoveryFrame(RxFrame& out) {
    if (!gateway_recovery_count_) return false;
    out = gateway_recovery_rx_[gateway_recovery_head_];
    gateway_recovery_head_ = (gateway_recovery_head_ + 1) % kGatewayRecoveryRxRing;
    --gateway_recovery_count_;
    return true;
}

bool LoraP2P::approveGatewayRecoveryInvitation(const RxFrame& frame, uint32_t expires_ms) {
    using namespace gateway_recovery_radio;
    const uint32_t now = millis();
    const uint32_t remaining = expires_ms - now;
    Invitation invitation;
    if (!remaining || remaining > kLifetimeMs || !gatewayRecoveryFrameForUs(frame)
            || !decodeInvitation(frame.payload, frame.payload_length, invitation)
            || !gatewayRecoveryInvitationFromUpstream(frame, invitation)) return false;
    auto& route = gateway_recovery_route_;
    if (frame.gateway_recovery_operational && gateway_recovery_key_scope_.generation) {
        // La primera invitación verificada de un relevo posterior usa la clave vigente como clave anterior.
        if ((gateway_recovery_ccm_ready_ && gateway_recovery_key_scope_.active(now)) || route.active(now)
                || invitation.generation <= gateway_recovery_key_scope_.generation) return false;
        clearGatewayRecoveryTransport();
        gateway_recovery_key_scope_ = {};
    }
    if (!gatewayRecoveryCipher()) return false;
    if (route.active(now)) {
        // El mismo repetidor puede conservar la ruta tras acreditar su arranque nuevo.
        if (route.upstream_boot != frame.tx_boot || route.root_boot != frame.identity.boot) route.forwarded = false;
        route.upstream_boot = frame.tx_boot;
        route.root_boot = frame.identity.boot;
        return true;
    }
    if (route.upstream) clearGatewayRecoveryTransport();
    bindGatewayRecoveryRoute(frame, invitation, gateway_recovery_ccm_ready_
        ? now + std::min(remaining, gateway_recovery_key_scope_.expires_ms - now) : expires_ms);
    return true;
}

LoraP2P::Status LoraP2P::sendGatewayRecoveryChallenge(uint16_t seq, const uint8_t* payload, uint8_t length) {
    using namespace gateway_recovery_radio;
    if (!initialized_) return Status::NOT_INITIALIZED;
    auto& route = gateway_recovery_route_;
    if (!route.active(millis()) || decodePayload(payload, length) != Phase::Challenge
            || memcmp(payload + 2, route.invitation.operation.data(), kOperationBytes)
            || memcmp(payload + kHeaderBytes, route.invitation.previous.data(), kUidBytes)
            || read32(payload + kHeaderBytes + kUidBytes) >= route.invitation.generation) return Status::INVALID_ARGS;
    const auto status = buildAndSend(route.upstream, node_id_, protocol::kAddrGateway, seq, kType, ttl_, payload, length,
                                     ownSecTs(seq), nullptr, nullptr, false, true);
    if (status == Status::OK) route.own_challenge_sent = true;
    return status;
}

LoraP2P::Status LoraP2P::forwardGatewayRecoveryFrame(const RxFrame& frame, bool operational) {
    using namespace gateway_recovery_radio;
    if (!initialized_) return Status::NOT_INITIALIZED;
    auto& route = gateway_recovery_route_;
    if (!route.active(millis()) || !gatewayRecoveryFrameForUs(frame) || frame.ttl <= 1 || frame.dest_id == node_id_)
        return Status::INVALID_ARGS;
    const auto phase = decodePayload(frame.payload, frame.payload_length);
    if (operational && phase != Phase::Invitation) return Status::INVALID_ARGS;
    const auto address = phase == Phase::Challenge ? frame.origin_id : frame.dest_id;
    uint8_t next_hop = protocol::kAddrBroadcast;
    RecoveryChild* child = nullptr;
    if (phase == Phase::Invitation) {
        Invitation invitation;
        if (!decodeInvitation(frame.payload, frame.payload_length, invitation)) return Status::INVALID_ARGS;
        if (operational) {
            if (!frame.gateway_recovery_operational || !sameRecoveryScope(invitation, route.invitation)
                    || frame.identity.boot != route.operational_root_boot || frame.tx_boot != route.operational_tx_boot
                    || frame.tx_counter != route.operational_counter || frame.seq != route.operational_approved_seq
                    || memcmp(frame.tx_uid, route.operational_tx_uid.data(), kUidBytes)
                    || invitation.issued_at != route.operational_issued_at) return Status::INVALID_ARGS;
            if (route.operational_forwarded && static_cast<int16_t>(frame.seq - route.operational_seq) <= 0) return Status::OK;
        } else {
            if ((frame.gateway_recovery_operational && gateway_recovery_key_scope_.generation)
                    || !gatewayRecoveryInvitationFromUpstream(frame, invitation)) return Status::INVALID_ARGS;
            if (route.forwarded && static_cast<int16_t>(frame.seq - route.forwarded_seq) <= 0) return Status::OK;
        }
    } else {
        child = &gateway_recovery_children_[address - 1];
        if (phase == Phase::Challenge) {
            if (child->hop && (child->hop != frame.hop_src || frame.identity.boot < child->boot
                    || memcmp(child->uid.data(), frame.identity.uid, kUidBytes))) return Status::INVALID_ARGS;
            next_hop = route.upstream;
        } else {
            next_hop = child->hop;
        }
    }
    const auto status = buildAndSend(next_hop, frame.origin_id, frame.dest_id, frame.seq, kType, frame.ttl - 1,
                                     frame.payload, frame.payload_length, frame.sec_ts, &frame, nullptr, false, true, operational);
    if (status == Status::OK && phase == Phase::Invitation) {
        if (operational) {
            route.operational_forwarded = true;
            route.operational_seq = frame.seq;
        } else {
            route.forwarded = true;
            route.forwarded_seq = frame.seq;
        }
    } else if (status == Status::OK && phase == Phase::Challenge) {
        child->hop = frame.hop_src;
        child->boot = frame.identity.boot;
        std::copy_n(frame.identity.uid, kUidBytes, child->uid.begin());
    }
    return status;
}

bool LoraP2P::readFrame(RxFrame& out) {
    if (ring_count_ == 0) return false;
    out = ring_[ring_head_];
    ring_head_ = (ring_head_ + 1) % kRxRing;
    ring_count_--;
    return true;
}

const char* LoraP2P::statusToString(Status s) {
    switch (s) {
        case Status::OK:               return "ok";
        case Status::NOT_INITIALIZED:  return "not_initialized";
        case Status::INIT_FAILED:      return "init_failed";
        case Status::CONFIG_FAILED:    return "config_failed";
        case Status::TX_FAILED:        return "tx_failed";
        case Status::INVALID_ARGS:     return "invalid_args";
        case Status::REGISTER_BACKOFF: return "register_backoff";
    }
    return "unknown";
}

uint16_t LoraP2P::crc16(const uint8_t* data, size_t len) {
    // Mismo algoritmo que el driver Modbus (polinomio 0xA001, init 0xFFFF).
    // Reproducido aquí para que el driver LoRa sea autocontenido.
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < len; ++i) {
        crc ^= static_cast<uint16_t>(data[i]);
        for (uint8_t bit = 0; bit < 8; ++bit) {
            if (crc & 0x0001) {
                crc = (crc >> 1) ^ 0xA001;
            } else {
                crc >>= 1;
            }
        }
    }
    return crc;
}
