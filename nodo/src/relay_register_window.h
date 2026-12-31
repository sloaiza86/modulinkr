#pragma once

#include <stdint.h>

class RelayRegisterWindow {
public:
    void reset(uint8_t selected) { parent_ = 0; route_ = selected; route_known_ = true; own_turns_ = 0; }
    bool stale(uint8_t parent) const { return route_known_ && route_ != parent; }

    bool observe(uint8_t parent, uint32_t boot, uint16_t seq, uint32_t received) {
        if (!parent || !boot || stale(parent) || (parent_ == parent && boot < boot_)) return false;
        if (parent_ == parent && boot_ == boot) {
            if (int16_t(seq - seq_) <= 0) return false;
            const uint32_t gap = received - received_;
            if (gap >= 4000 && gap <= 120000) {
                // Un eco perdido no debe duplicar el plazo ya conocido.
                if (!measured_ || gap < period_ + period_ / 2) period_ = gap;
                measured_ = true;
            }
        } else {
            period_ = kInitialPeriodMs;
            measured_ = false;
        }
        parent_ = parent; boot_ = boot; seq_ = seq; received_ = received;
        available_ = true;
        downstream_ = false;
        return true;
    }

    bool tracking(uint8_t parent, uint32_t now) const {
        return parent_ && parent_ == parent && now - received_ <= 2 * period_ + 1500;
    }
    bool permits(uint8_t parent, uint32_t now) const {
        return !tracking(parent, now) || (available_ && now - received_ < 1000);
    }
    uint32_t configTrialOpportunityMs(uint8_t parent, uint32_t now) const {
        if (!tracking(parent, now)) return 0;
        // Dos anuncios iniciales cubren un turno cedido. Un eco más espaciado aporta su periodo observado.
        return period_ > 2 * kInitialPeriodMs ? period_ : 2 * kInitialPeriodMs;
    }
    void close() { available_ = false; }
    void ownTurn() { if (own_turns_ < 2) ++own_turns_; }
    bool downstreamDue(bool known_child) const { return own_turns_ >= (known_child ? 1 : 2); }
    void reserveDownstream() { downstream_ = true; own_turns_ = 0; close(); }
    bool downstreamTurn(uint16_t seq) const { return parent_ && downstream_ && seq_ == seq; }

private:
    static constexpr uint32_t kInitialPeriodMs = 30000;
    uint8_t parent_ = 0, route_ = 0, own_turns_ = 0;
    bool route_known_ = false;
    uint32_t boot_ = 0, received_ = 0, period_ = kInitialPeriodMs;
    uint16_t seq_ = 0;
    bool available_ = false, measured_ = false, downstream_ = false;
};
