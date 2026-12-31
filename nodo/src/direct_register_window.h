#pragma once

#include <stdint.h>

class DirectRegisterWindow {
public:
    void observe(uint32_t boot, uint16_t seq, uint32_t now) {
        if (!boot || (boot_ && boot < boot_)) return;
        if (boot_ == boot) {
            if (int16_t(seq - seq_) <= 0) return;
            const uint32_t gap = now - received_;
            // Dos beacons casi seguidos pueden proceder de una petición explícita.
            // Ese intervalo no representa el periodo normal de emisión.
            if (gap >= 4000 && gap <= 300000) {
                const uint32_t cycles = (gap + period_ / 2) / period_;
                const bool missed = measured_ && cycles >= 2 && cycles <= 4 &&
                    gap + kCadMarginMs >= cycles * period_ && gap <= cycles * period_ + kCadMarginMs;
                if (!missed) period_ = gap;
                measured_ = true;
            }
        } else {
            period_ = kInitialPeriodMs;
            measured_ = false;
            alternate_root_ = false;
            contender_seen_ = false;
            clearBackoff();
        }
        // Un anuncio nuevo cambia la referencia del turno. Cada parte conserva su sorteo.
        backoff_scheduled_ = false;
        alternate_root_ = !alternate_root_;
        recovery_start_ = false;
        if (contender_seen_ && now - contender_at_ >= 2 * period_) contender_seen_ = false;
        boot_ = boot;
        seq_ = seq;
        received_ = now;
    }

    bool permits(uint32_t now, uint32_t part_air, uint32_t beacon_air, bool wait_for_root = false) const {
        if (!boot_) return true;
        const uint32_t elapsed = now - received_;
        const uint32_t needed = part_air + beacon_air + kCadMarginMs;
        if (elapsed >= 2 * period_) {
            // Tras dos ausencias, una parte propia deja libre la tercera recepción prevista.
            // Si falta una referencia medida o apenas queda turno para emitir, se mantiene la salida normal.
            const uint32_t third = 3 * period_;
            if (wait_for_root || !measured_ || elapsed >= third + kCadMarginMs ||
                needed + kInitialLaunchMs >= period_) return true;
            return elapsed <= third - needed;
        }
        // Una parte ya recibida puede esperar un beacon retrasado sin ocupar el transmisor.
        if (wait_for_root && elapsed >= period_) return false;
        const uint32_t phase = elapsed % period_;
        // La primera referencia aún no revela el periodo. Se concede una salida al recibirla.
        if (!measured_ && elapsed < period_) return elapsed <= kInitialLaunchMs;
        // Si una trama larga no cabe en el periodo, se aprovecha su comienzo.
        // La radio conserva el CAD y el límite de reintentos.
        if (needed >= period_) return phase <= kInitialLaunchMs;
        // Una predicción sin beacon recibido deja 800 ms para el final de su recepción.
        if (elapsed >= period_ && phase < kCadMarginMs) return false;
        return phase <= period_ - needed;
    }

    uint32_t echoLifetime(uint32_t beacon_ms, uint32_t child_ms) const {
        // El tiempo se mide desde que vence el jitter del eco. Deben caber el
        // eco, el arranque y la parte del hijo antes del próximo beacon raíz.
        const uint32_t reserved = 2 * beacon_ms + child_ms + kInitialLaunchMs + kCadMarginMs;
        return period_ > reserved + kInitialLaunchMs ? period_ - reserved : kInitialLaunchMs;
    }

    bool heardRoot() const { return boot_ != 0; }
    void noteContender(uint32_t now) {
        contender_seen_ = true;
        contender_at_ = now;
    }
    bool freshRecoveryRoot(uint32_t now) const {
        return measured_ && !recovery_start_ && now - received_ < kEarlyStartMs;
    }
    bool openRecovery(uint32_t now, uint32_t shared_turn_ms) {
        if (!freshRecoveryRoot(now)) return false;
        if (!alternate_root_ && period_ < shared_turn_ms + kEarlyStartMs) return false;
        backoff_scheduled_ = false;
        recovery_start_ = true;
        return true;
    }
    void clearBackoff() {
        backoff_fragment_ = UINT8_MAX;
        backoff_scheduled_ = false;
    }
    void deferBackoff() { backoff_scheduled_ = false; }
    bool backoffDue(uint32_t now) const {
        return backoff_scheduled_ && int32_t(now - backoff_due_) >= 0;
    }
    bool contentionReady(uint8_t fragment, uint32_t now, uint32_t part_air, uint32_t beacon_air,
                         uint32_t max_part_air, uint32_t (*draw)()) {
        if (backoff_fragment_ != fragment) {
            backoff_entropy_ = draw();
            backoff_fragment_ = fragment;
            backoff_scheduled_ = false;
        }
        if (!backoff_scheduled_) {
            uint32_t delay_ms = (backoff_entropy_ >> 1) % (kCadMarginMs + 1);
            // La salida tardía deja terminar una parte completa y la respuesta del Gateway.
            const uint32_t late = delay_ms + max_part_air + beacon_air + 2 * kCadMarginMs;
            const uint32_t age = now - received_;
            if (recovery_start_ && age < kEarlyStartMs) {
                // El eco se programa a partir de 100 ms. El sorteo vence antes de ofrecerlo.
                delay_ms = (backoff_entropy_ >> 1) % (kEarlyStartMs - age + 1);
            } else if (contender_seen_ && now - contender_at_ < 2 * period_ &&
                (backoff_entropy_ & 1) && measured_ && age < period_ && late < period_ - age &&
                permits(now + late, part_air, beacon_air)) {
                delay_ms = late;
            }
            while (delay_ms && !permits(now + delay_ms, part_air, beacon_air)) delay_ms /= 2;
            backoff_due_ = now + delay_ms;
            backoff_scheduled_ = true;
        }
        return backoffDue(now);
    }
    uint32_t periodFor(uint32_t boot) const { return boot && boot == boot_ ? period_ : 0; }

    bool receiveOpportunity(uint32_t now, uint32_t work_ms, uint32_t beacon_ms, uint32_t reply_ms) const {
        if (!boot_) return false;
        const uint32_t age = now - received_;
        // El jitter del eco y el procesamiento de la recepción preceden a la siguiente muestra.
        if (age < kInitialLaunchMs) return true;
        // Un único beacon permite buscar con el periodo inicial de 30 s. Si se pierden
        // varios, se conserva la oportunidad de recepción cada periodo, con tiempo libre entre ellas.
        const uint32_t phase = age % period_;
        // El Pi da prioridad a un ACK pendiente antes de emitir el beacon vencido.
        // Los dos límites conservan tiempo para las mediciones en cada periodo.
        uint32_t lead = work_ms + beacon_ms + kCadMarginMs;
        if (lead > period_ / 2) lead = period_ / 2;
        uint32_t late = reply_ms + kCadMarginMs;
        if (late > period_ / 4) late = period_ / 4;
        return phase >= period_ - lead || (age >= period_ && phase < late);
    }

private:
    static constexpr uint32_t kInitialPeriodMs = 30000;
    static constexpr uint32_t kInitialLaunchMs = 1400;
    static constexpr uint32_t kCadMarginMs = 800;
    static constexpr uint32_t kEarlyStartMs = 75;
    uint32_t boot_ = 0, received_ = 0, period_ = kInitialPeriodMs;
    uint16_t seq_ = 0;
    bool measured_ = false;
    uint8_t backoff_fragment_ = UINT8_MAX;
    uint32_t backoff_entropy_ = 0, backoff_due_ = 0;
    bool backoff_scheduled_ = false;
    uint32_t contender_at_ = 0;
    bool contender_seen_ = false, alternate_root_ = false, recovery_start_ = false;
};
