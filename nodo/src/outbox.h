// ModuLinkr, bandeja de muestras no entregadas (outbox)
//
// Retiene las muestras que no llegaron al gateway por LoRa, a la espera
// de una salida alternativa. La usan los dos roles:
//
//   - Nodo sin NB-IoT: muestras propias (capturadas sin ruta, o con
//     reintentos agotados). Se vacía entregándolas a un supernodo
//     (custodia, frame-format.md §8) o por el padre si la ruta vuelve.
//   - Supernodo: además de las propias, muestras ajenas aceptadas en
//     custodia. Se vacía publicando batches NB-IoT (batch-format.md).
//
// Cada entrada conserva el seq original de su trama LoRa, el millis() de
// captura o recepción y el ts de captura (v2.1, frame-format.md §3.1).
// El ts es INMUTABLE una vez fijado (ts_fixed): se fija en la primera
// serialización (trama LoRa o batch) y no se recalcula nunca, para que la
// identidad (origin, ts, seq) sea idéntica por todos los caminos de
// entrega. Una muestra que aún no viajó (ts_fixed=false) puede recibir su
// ts retroactivamente si el reloj sincroniza (batch-format.md §6).

#pragma once

#include <Arduino.h>
#include "route_trace.h"
#include "device_identity.h"
#include "pending.h"

class Outbox {
public:
    static constexpr uint8_t kMaxValues = 8;
    static constexpr size_t  kCapacity  = 128;
    static_assert(kCapacity <= UINT8_MAX, "Outbox count must fit in the snapshot header");

    struct Entry {
        deviceid::Stamp identity;
        bool     in_use     = false;
        uint16_t receipt_bit = 0;  // Posición en el lote celular actual. Tras reiniciar se vuelve a enviar.
        uint8_t  origin     = 0;   // node.id que capturó la muestra
        uint16_t seq        = 0;   // seq original de la trama LoRa
        uint32_t capture_ms = 0;   // millis() de captura o recepción
        uint32_t ts         = 0;   // epoch de captura; 0 = sin hora
        bool     ts_fixed   = false;  // true: el ts ya viajó y es inmutable
        uint8_t  n_values   = 0;
        float    values[kMaxValues] = {};
        uint8_t path_len = 0;
        uint8_t path[routing::kMaxPath] = {};
        uint32_t path_at = 0;
        uint8_t  st[kMaxValues] = {};  // v3.2: byte de estado por read
    };

    enum class Admission { Stored, Duplicate, Full, StorageError, Conflict };

    // Conserva las muestras anteriores si falta espacio o falla el guardado.
    //   ts / ts_fixed  ts de captura según la regla de inmutabilidad de
    //                  arriba (para custodia: el ts de la trama recibida,
    //                  siempre fijado).
    //   st             byte de estado por read (v3.2), mismo orden que
    //                  values; nullptr = todo ok.
    bool push(uint8_t origin, uint16_t seq, const float* values,
              const uint8_t* st, uint8_t n_values, uint32_t capture_ms,
              uint32_t ts, bool ts_fixed, const uint8_t* path = nullptr,
              uint8_t path_len = 0, uint32_t path_at = 0, const deviceid::Stamp* identity = nullptr);

    Admission accept(uint8_t origin, const PendingQueue::Entry& sample,
                     const uint8_t* path = nullptr, uint8_t path_len = 0, uint32_t path_at = 0,
                     size_t admission_space = kCapacity);

    // Las muestras propias ocupan espacio físico, pero no consumen la cuota de custodia.
    size_t custodySpace(uint8_t own_origin, size_t limit) const;

    // La fecha cero es un valor de captura, también al retirar un reintento agotado.
    bool remove(uint8_t origin, uint16_t seq, uint32_t boot, uint32_t ts, const uint8_t* uid = nullptr);

    // Al fallar el guardado se conservan las copias también en RAM.
    bool discardRejectedZeroCapture(uint8_t origin, const PendingQueue::Entry& sample);

    // Entrada más antigua de un origen concreto (0 = cualquiera).
    // nullptr si no hay.
    Entry* oldest(uint8_t origin = 0);

    size_t count() const { return count_; }
    size_t space() const { return kCapacity - count_; }
    bool storageHealthy() const { return storage_ok_; }
    const char* preservePending(uint8_t origin, const PendingQueue& pending);
    bool waitingForAck(const Entry& entry) const;

    // Iteración simple para construir batches: entrada i en uso o nullptr.
    Entry* at(size_t i) { return (i < kCapacity && entries_[i].in_use) ? &entries_[i] : nullptr; }
    static constexpr size_t capacity() { return kCapacity; }

    size_t finishBatch(uint16_t stored_mask);

    // Carga lo que quedó guardado del arranque anterior. Se llama una vez, con
    // LittleFS ya montado. `now_ms` es el millis() de ese momento: los millis
    // de captura no sobreviven al reinicio y se reparten desde ahí para
    // conservar el orden, que es lo único que ese campo decide.
    void begin(uint32_t now_ms);

private:
    // Vuelca la bandeja entera al sistema de archivos. Se llama sola en cada
    // cambio; nadie de fuera tiene que acordarse.
    void save();
    template <typename Transfer> bool transferSnapshot(Transfer transfer) const;

    Entry  entries_[kCapacity];
    size_t count_ = 0;
    bool storage_ok_ = true;
    bool snapshot_loaded_ = true;
    const PendingQueue* preserved_pending_ = nullptr;
    uint8_t preserved_origin_ = 0;
    bool   restoring_ = false;   // true mientras begin() restaura, para no
                                // reescribir el archivo en cada entrada
};
