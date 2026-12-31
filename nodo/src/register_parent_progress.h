#pragma once

#include "device_identity.h"
#include "protocol.h"
#include <cstring>

class RegisterParentProgress {
public:
    bool bound() const { return parent_ != 0; }
    void clear() { parent_ = 0; next_ = 0; invalid_ = false; sequence_known_ = false; }
    void invalidate() { invalid_ = true; }
    void expire(uint32_t now, uint32_t max_absence) {
        if (next_ && now - lost_ms_ >= max_absence) clear();
    }

    void checkIdentity(uint8_t address, const uint8_t* uid, uint32_t boot) {
        if (!bound()) return;
        const auto* expected = address == parent_ ? &peer_ : address == protocol::kAddrGateway ? &gateway_ : nullptr;
        if (expected && (expected->boot != boot || memcmp(expected->uid, uid, sizeof(expected->uid)))) invalidate();
    }

    bool verified(uint8_t parent, const uint8_t* sender_uid, uint32_t sender_boot,
                  const uint8_t* gateway_uid, uint32_t gateway_boot) const {
        deviceid::Stamp sender, gateway;
        return deviceid::peer(parent, sender) && sender.boot == sender_boot && sender_boot &&
               !memcmp(sender.uid, sender_uid, sizeof(sender.uid)) &&
               deviceid::peer(protocol::kAddrGateway, gateway) && gateway.boot == gateway_boot && gateway_boot &&
               !memcmp(gateway.uid, gateway_uid, sizeof(gateway.uid));
    }
    bool stale(uint8_t parent, uint16_t seq, uint32_t now, uint32_t max_absence) const {
        return next_ && now - lost_ms_ < max_absence && matches(parent) && int16_t(seq - seq_) <= 0;
    }
    void observe(uint16_t seq) {
        if (!sequence_known_ || int16_t(seq - seq_) > 0) seq_ = seq;
        sequence_known_ = true;
    }

    void bind(uint8_t parent, uint16_t seq) {
        clear();
        const auto own = deviceid::own();
        deviceid::Stamp peer;
        uint8_t tag = 0;
        for (uint8_t b : own.catalog) tag |= b;
        if (!own.boot || !tag || !deviceid::peer(parent, peer) || !peer.boot ||
            !deviceid::peer(protocol::kAddrGateway, gateway_) || !gateway_.boot) return;
        parent_ = parent;
        seq_ = seq;
        sequence_known_ = true;
        own_ = own;
        peer_ = peer;
    }

    void bindForTrial(uint8_t parent) {
        // La identidad basta para calcular el plazo directo. Reanudar un índice
        // requiere además la secuencia de un anuncio autenticado antes de perder la ruta.
        if (matches(parent)) return;
        bind(parent, 0);
        sequence_known_ = false;
    }

    bool canPark(uint8_t parent) const { return sequence_known_ && matches(parent); }

    bool matches(uint8_t parent) const {
        if (!parent_ || parent_ != parent || invalid_) return false;
        const auto own = deviceid::own();
        deviceid::Stamp peer;
        deviceid::Stamp gateway;
        return deviceid::peer(parent, peer) && deviceid::peer(protocol::kAddrGateway, gateway) &&
               gateway.boot == gateway_.boot && !memcmp(gateway.uid, gateway_.uid, sizeof(gateway.uid)) &&
               peer.boot == peer_.boot && own.boot == own_.boot &&
               !memcmp(peer.uid, peer_.uid, sizeof(peer.uid)) &&
               !memcmp(own.uid, own_.uid, sizeof(own.uid)) &&
               !memcmp(own.catalog, own_.catalog, sizeof(own.catalog));
    }

    uint32_t gatewaySession(uint8_t parent) const { return matches(parent) ? gateway_.boot : 0; }

    void park(uint8_t next, uint32_t now) { next_ = next; lost_ms_ = now; }
    uint8_t recover(uint8_t parent, uint16_t seq, uint32_t now, uint32_t max_absence) const {
        return next_ && now - lost_ms_ < max_absence && int16_t(seq - seq_) > 0 && matches(parent) ? next_ : 0;
    }

private:
    deviceid::Stamp own_{}, peer_{}, gateway_{};
    uint32_t lost_ms_ = 0;
    uint16_t seq_ = 0;
    uint8_t parent_ = 0, next_ = 0;
    bool invalid_ = false, sequence_known_ = false;
};
