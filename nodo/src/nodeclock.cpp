// Reloj de captura y orden de las referencias de hora del gateway.

#include "nodeclock.h"
#include "protocol.h"
#include <esp_timer.h>

namespace nodeclock {
namespace {
portMUX_TYPE clock_lock = portMUX_INITIALIZER_UNLOCKED;
uint32_t anchor_epoch = 0;
uint32_t anchor_uptime_s = 0;
uint32_t correction_s = 0;
uint32_t gateway_boot = 0;
uint32_t gateway_epoch = 0;
uint16_t gateway_seq = 0;
uint32_t gateway_rx_s = 0;
uint32_t candidate_rx_s = 0;
uint32_t candidate_epoch = 0;
uint16_t candidate_seq = 0;

bool sequenceAfter(uint16_t current, uint16_t previous) {
    const uint16_t distance = current - previous;
    return distance && distance < 0x8000;
}

// Tras una ausencia larga, la secuencia de 16 bits puede haber dado vueltas.
// Dos referencias que avanzan tanto en origen como en recepción permiten
// recuperar el orden. Un duplicado o una marca anterior al último origen
// conocido no acreditan una referencia nueva.
bool confirmAfterGap(uint32_t now_s, uint32_t epoch, uint16_t seq) {
    if (now_s - gateway_rx_s <= protocol::kSecFreshnessWindowS || epoch <= gateway_epoch) return false;
    if (candidate_epoch && now_s > candidate_rx_s && now_s - candidate_rx_s <= protocol::kSecFreshnessWindowS &&
        epoch > candidate_epoch && sequenceAfter(seq, candidate_seq)) {
        const uint32_t source_gap = epoch - candidate_epoch;
        const uint32_t local_gap = now_s - candidate_rx_s;
        const uint32_t difference = source_gap > local_gap ? source_gap - local_gap : local_gap - source_gap;
        if (difference <= protocol::kSecFreshnessWindowS) return true;
    }
    if (!candidate_epoch || now_s - candidate_rx_s > protocol::kSecFreshnessWindowS || seq != candidate_seq) {
        candidate_epoch = epoch;
        candidate_seq = seq;
        candidate_rx_s = now_s;
    }
    return false;
}

// Una marca de radio incluye un retraso desconocido. Si quedó por detrás
// del reloj, se recupera un segundo cada cuatro hasta absorber la diferencia.
uint32_t epochAtUptime(uint32_t uptime_s) {
    if (!anchor_epoch) return 0;
    const uint32_t steps = uptime_s > anchor_uptime_s ? uptime_s / 4 - anchor_uptime_s / 4 : 0;
    return anchor_epoch + (uptime_s - anchor_uptime_s) - (steps < correction_s ? steps : correction_s);
}

uint32_t uptimeSeconds() {
    return static_cast<uint32_t>(esp_timer_get_time() / 1000000);
}

void setAnchor(uint32_t epoch) {
    anchor_uptime_s = uptimeSeconds();
    anchor_epoch = epoch;
    correction_s = 0;
}
}

void begin() {}

void sync(uint32_t epoch_now_s) {
    if (!epoch_now_s) return;
    portENTER_CRITICAL(&clock_lock);
    setAnchor(epoch_now_s);
    portEXIT_CRITICAL(&clock_lock);
}

void syncIfUnset(uint32_t epoch_now_s) {
    if (!epoch_now_s) return;
    portENTER_CRITICAL(&clock_lock);
    if (!anchor_epoch) setAnchor(epoch_now_s);
    portEXIT_CRITICAL(&clock_lock);
}

bool syncGateway(uint32_t source_epoch, uint32_t source_boot, uint16_t seq) {
    if (!source_epoch || !source_boot) return false;
    portENTER_CRITICAL(&clock_lock);
    const bool same_session = source_boot == gateway_boot;
    const uint32_t uptime_s = uptimeSeconds();
    if (source_boot < gateway_boot ||
        (same_session && !sequenceAfter(seq, gateway_seq) && !confirmAfterGap(uptime_s, source_epoch, seq))) {
        portEXIT_CRITICAL(&clock_lock);
        return false;
    }

    const uint32_t current = epochAtUptime(uptime_s);
    // Solo hay prueba de retroceso cuando retrocede la hora de generación
    // entre dos tramas ordenadas de la misma sesión del gateway.
    const bool gateway_stepped_back = same_session && source_epoch < gateway_epoch;
    const bool gradual = current > source_epoch && !gateway_stepped_back;
    anchor_epoch = gradual ? current : source_epoch;
    anchor_uptime_s = uptime_s;
    correction_s = gradual ? current - source_epoch : 0;
    gateway_boot = source_boot;
    gateway_seq = seq;
    gateway_epoch = source_epoch;
    gateway_rx_s = uptime_s;
    candidate_epoch = 0;
    portEXIT_CRITICAL(&clock_lock);
    return true;
}

bool synced() {
    portENTER_CRITICAL(&clock_lock);
    const bool ready = anchor_epoch != 0;
    portEXIT_CRITICAL(&clock_lock);
    return ready;
}

uint32_t epochNow() {
    portENTER_CRITICAL(&clock_lock);
    const uint32_t epoch = epochAtUptime(uptimeSeconds());
    portEXIT_CRITICAL(&clock_lock);
    return epoch;
}

uint32_t epochAt(uint32_t ms) {
    portENTER_CRITICAL(&clock_lock);
    const uint64_t uptime_ms = static_cast<uint64_t>(esp_timer_get_time()) / 1000;
    const uint32_t age_ms = static_cast<uint32_t>(uptime_ms) - ms;
    const uint32_t epoch = epochAtUptime(static_cast<uint32_t>((uptime_ms >= age_ms ? uptime_ms - age_ms : 0) / 1000));
    portEXIT_CRITICAL(&clock_lock);
    return epoch;
}
}
