// ModuLinkr, cola de tramas pendientes de ACK
//
// Implementa la cola de reconciliación de frame-format.md §5: cada trama
// TELEMETRY enviada entra aquí y sale cuando llega su ACK, o cuando agota
// timeout y reintentos.
//
// Las muestras no confirmadas pasan a la outbox para respaldo NB-IoT o
// custodia. La espera del ACK empieza tras la confirmación TX del módulo.

#pragma once

#include <Arduino.h>
#include "device_identity.h"

class PendingQueue {
public:
    // Valores por muestra que la cola puede retener. La fase 1 usa 2
    // (temp + hum del XY-MD02); margen para configs mayores.
    static constexpr uint8_t kMaxValues = 8;

    // Tramas pendientes de acuse LoRa. La bandeja de custodia tiene su propia capacidad.
    static constexpr size_t kCapacity = 32;

    struct Entry {
        deviceid::Stamp identity;
        uint8_t responder_uid[6] = {};
        bool emitted = false;
        bool from_outbox = false;
        bool retention_pending = false;
        bool     in_use  = false;
        uint16_t seq     = 0;
        uint32_t sent_ms = 0;   // millis() de TXP2P DONE o del último aplazamiento
        bool awaiting_tx = true;  // en cola o esperando la respuesta del módulo
        bool tx_failed = false;  // fallo local, sin esperar un ACK imposible
        uint32_t capture_ms = 0;  // millis() de la captura de la muestra
        uint32_t ts      = 0;   // epoch de captura tal como viajó en la trama
                                // (v2.1, INMUTABLE: los reintentos y la outbox
                                // lo reutilizan tal cual; 0 = sin hora)
        uint32_t timeout_ms = 0;  // vencimiento del intento actual; 0 = usar el base de firstExpired (backoff mac.md §4.4)
        uint8_t  retries = 0;   // reintentos ya consumidos
        uint8_t  dest    = 0xFF;  // destino final: 0xFF gateway, otro = supernodo (custodia)
        uint8_t  n_values = 0;
        float    values[kMaxValues] = {};
        uint8_t  st[kMaxValues] = {};  // v3.2: byte de estado por read; los
                                       // reintentos reutilizan los mismos
    };

    // Registra una trama aceptada por el driver, todavía sin plazo de ACK.
    // Si la cola está llena, conserva las entradas en vuelo y devuelve false.
    //   dest        0xFF para la ruta normal al gateway; el id de un
    //               supernodo cuando la trama viaja en custodia (§8).
    //   capture_ms  millis() de la captura de la muestra.
    //   ts          epoch de captura tal como se serializó en la trama
    //               (0 = sin hora). Viaja con la entrada hacia la outbox.
    //   st          byte de estado por read (v3.2), mismo orden que values.
    bool push(uint16_t seq, const float* values, const uint8_t* st,
              uint8_t n_values, uint32_t now_ms, uint8_t dest,
              uint32_t capture_ms, uint32_t ts, uint32_t timeout_ms = 0, const deviceid::Stamp* identity = nullptr,
              bool from_outbox = false);

    // Procesa un ACK entrante. Devuelve true si el seq estaba en cola
    // (la entrada se libera) y deja en dest_out el destino que llevaba.
    bool ack(uint16_t seq, uint8_t& dest_out, uint8_t expected = 0, uint32_t boot = 0, uint32_t ts = 0,
             const uint8_t* uid = nullptr, const uint8_t* responder_uid = nullptr, bool* from_outbox = nullptr);

    // Un rechazo con fecha cero solo identifica una captura que llegó a emitirse.
    Entry* findEmittedZeroCapture(uint16_t seq, uint8_t dest, uint32_t boot,
                                  const uint8_t* owner_uid, const uint8_t* responder_uid);

    // Devuelve la primera entrada cuyo timeout venció, o nullptr.
    // El llamante decide: reintentar (markRetry) o abandonar (drop).
    Entry* firstExpired(uint32_t now_ms, uint32_t timeout_ms);

    // Reserva un reintento aceptado por el driver. El plazo empieza con DONE.
    void markRetry(Entry& e, uint32_t now_ms);

    // Resuelve la transmisión local sin recrear entradas ya confirmadas por ACK.
    Entry* txResult(uint16_t seq, uint8_t dest, uint32_t boot, uint32_t ts, const uint8_t* uid, const uint8_t* responder_uid, uint32_t now_ms, bool sent);

    // Una cola llena aplaza el intento sin consumir el presupuesto de radio.
    void deferRetry(Entry& e, uint32_t now_ms);

    // Libera una entrada (ACK tardío imposible: ya no se reconocerá).
    void drop(Entry& e);

    size_t count() const { return count_; }
    const Entry* at(size_t i) const {
        return i < kCapacity && entries_[i].in_use ? &entries_[i] : nullptr;
    }

private:
    Entry  entries_[kCapacity];
    size_t count_ = 0;

};
