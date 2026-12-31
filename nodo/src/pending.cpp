// ModuLinkr, cola de tramas pendientes de ACK (implementación)

#include "pending.h"
#include <cstring>

bool PendingQueue::push(uint16_t seq, const float* values, const uint8_t* st,
                        uint8_t n_values, uint32_t now_ms, uint8_t dest,
                        uint32_t capture_ms, uint32_t ts, uint32_t timeout_ms, const deviceid::Stamp* identity,
                        bool from_outbox) {
    if (n_values > kMaxValues) n_values = kMaxValues;

    // Busca un hueco libre.
    for (size_t i = 0; i < kCapacity; ++i) {
        if (!entries_[i].in_use) {
            Entry& e = entries_[i];
            e.in_use     = true;
            e.identity = identity ? *identity : deviceid::own();
            e.emitted = false;
            e.from_outbox = from_outbox;
            e.retention_pending = false;
            e.seq        = seq;
            e.sent_ms    = now_ms;
            e.awaiting_tx = true;
            e.tx_failed = false;
            e.capture_ms = capture_ms;
            e.ts         = ts;
            e.timeout_ms = timeout_ms;
            e.retries    = 0;
            e.dest       = dest;
            e.n_values   = n_values;
            for (uint8_t v = 0; v < n_values; ++v) {
                e.values[v] = values[v];
                e.st[v]     = (st != nullptr) ? st[v] : 0;
            }
            count_++;
            return true;
        }
    }

    return false;
}

bool PendingQueue::ack(uint16_t seq, uint8_t& dest_out, uint8_t expected, uint32_t boot, uint32_t ts,
                       const uint8_t* uid, const uint8_t* responder_uid, bool* from_outbox) {
    for (auto& e : entries_) {
        if (e.in_use && e.seq == seq && (!expected || e.dest == expected) && (!boot || e.identity.boot == boot) &&
            (!ts || e.ts == ts) && (!uid || !memcmp(uid, e.identity.uid, 6)) &&
            (!responder_uid || !e.emitted || !memcmp(responder_uid, e.responder_uid, 6))) {
            dest_out = e.dest;
            if (from_outbox) *from_outbox = e.from_outbox;
            e.in_use = false;
            count_--;
            return true;
        }
    }
    return false;  // ACK de una trama ya purgada: se descarta en silencio
}

PendingQueue::Entry* PendingQueue::findEmittedZeroCapture(uint16_t seq, uint8_t dest, uint32_t boot,
                                                        const uint8_t* owner_uid, const uint8_t* responder_uid) {
    Entry* match = nullptr;
    for (auto& entry : entries_) {
        if (entry.in_use && entry.emitted && entry.seq == seq && entry.dest == dest && entry.ts == 0 &&
            entry.identity.boot == boot && !memcmp(entry.identity.uid, owner_uid, sizeof(entry.identity.uid)) &&
            !memcmp(entry.responder_uid, responder_uid, sizeof(entry.responder_uid))) {
            if (match) return nullptr;
            match = &entry;
        }
    }
    return match;
}

PendingQueue::Entry* PendingQueue::firstExpired(uint32_t now_ms,
                                                uint32_t timeout_ms) {
    for (size_t i = 0; i < kCapacity; ++i) {
        if (!entries_[i].in_use || entries_[i].awaiting_tx) continue;
        if (entries_[i].tx_failed) return &entries_[i];
        // Backoff por entrada (mac.md §4.4): si la entrada trae su propio
        // vencimiento (reintentos), se usa; si no (primer intento), el base.
        const uint32_t thr = entries_[i].timeout_ms != 0
                                 ? entries_[i].timeout_ms
                                 : timeout_ms;
        if ((now_ms - entries_[i].sent_ms) >= thr) {
            return &entries_[i];
        }
    }
    return nullptr;
}

void PendingQueue::markRetry(Entry& e, uint32_t now_ms) {
    e.retries++;
    e.sent_ms = now_ms;
    e.awaiting_tx = true;
    e.tx_failed = false;
}

PendingQueue::Entry* PendingQueue::txResult(uint16_t seq, uint8_t dest, uint32_t boot, uint32_t ts, const uint8_t* uid, const uint8_t* responder_uid, uint32_t now_ms, bool sent) {
    for (auto& e : entries_) {
        if (e.in_use && e.awaiting_tx && e.seq == seq && e.dest == dest && e.ts == ts &&
            e.identity.boot == boot && !memcmp(e.identity.uid, uid, 6)) {
            if (sent) {
                memcpy(e.responder_uid, responder_uid, sizeof(e.responder_uid));
                e.emitted = true;
            }
            e.sent_ms = now_ms;
            e.awaiting_tx = false;
            e.tx_failed = !sent;
            return &e;
        }
    }
    return nullptr;
}

void PendingQueue::deferRetry(Entry& e, uint32_t now_ms) {
    e.sent_ms = now_ms;
    e.awaiting_tx = false;
    e.tx_failed = false;
}

void PendingQueue::drop(Entry& e) {
    if (e.in_use) {
        e.in_use = false;
        count_--;
    }
}
