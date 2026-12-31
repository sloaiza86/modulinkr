// ModuLinkr, capa de red mesh en árbol (frame-format.md §2)
//
// Tres responsabilidades:
//
//   1. Tabla de vecinos alimentada por beacons: quién se oye, a cuántos
//      saltos del gateway está y con qué RSSI.
//   2. Selección y mantenimiento del padre: el vecino con menor hop_count
//      (desempate por RSSI, con histéresis para no oscilar). El padre se
//      invalida por silencio (sin beacon en beacon_timeout_ms) o por
//      fallo de entrega (parent_missed_frames tramas consecutivas sin ACK).
//   3. Tabla de ruta inversa: por qué hijo llegó cada origen, para
//      devolver los ACKs del gateway por el mismo camino.
//
// Este módulo no toca la radio: decide y recuerda. El main consulta y
// ordena los envíos al driver LoRa.

#pragma once

#include <Arduino.h>
#include <cstring>
#include "protocol.h"
#include "device_identity.h"

class Mesh {
public:
    // Parámetros del bloque mesh del config (node-config.md §4.2).
    //   self_id: id propio, para la regla anti-bucle (no adoptar a quien
    //   me anuncia como su padre).
    //   parent_min_rssi: RSSI mínimo del beacon para que un vecino sea
    //   elegible como padre. Los más débiles entran en la tabla (para
    //   diagnóstico) pero nunca se eligen.
    //   relay_enabled: permite anunciar la ruta propia para otros nodos.
    void begin(uint8_t self_id,
               uint32_t beacon_timeout_ms,
               int16_t parent_min_rssi,
               uint8_t hysteresis_db,
               uint8_t missed_limit,
               bool relay_enabled);

    // Beacon escuchado: actualiza la tabla de vecinos, reevalúa el padre
    // y, si procede, programa la re-emisión (una por seq, con jitter).
    //   advertised_parent: el parent_id que anuncia el emisor (0x00 en el
    //   gateway). Alimenta la regla anti-bucle de la selección de padre.
    //   epoch: hora del gateway que trae el beacon (v2.1); se retiene para
    //   re-emitirla INTACTA en el eco (frame-format.md §7.2). La
    //   sincronización del reloj propio la hace el llamante (main), no
    //   este módulo.
    //   sec_ts: sobre de seguridad del beacon (v2.2); se retiene igual que
    //   el epoch para que el eco re-cifre con el nonce correcto (§14.3).
    void onBeacon(uint8_t from_id,
                  uint8_t hop_count,
                  uint8_t advertised_parent,
                  int16_t rssi,
                  uint16_t beacon_seq,
                  uint8_t ttl,
                  uint32_t epoch,
                  uint32_t sec_ts,
                  uint32_t now_ms, const deviceid::Stamp& root);

    // Prueba de vida de un vecino por una trama que NO es su beacon.
    //
    // El beacon es la señal de vida diseñada para esto, pero no es la única
    // que existe: si de un vecino están llegando tramas, ese vecino se oye, y
    // caducarlo por no haber recibido su beacon contradice lo que se acaba de
    // recibir de él. Pasó el 1-ago-2026 durante una difusión de firmware: el
    // nodo daba por perdido al gateway mientras recibía de él dos mil
    // fragmentos, y al quedarse huérfano se ponía a buscar supernodo, que es
    // una ráfaga de transmisiones propias justo cuando peor viene.
    //
    // Solo refresca la caducidad de un vecino que ya se conoce. No crea
    // vecinos ni cambia de padre: para eso hace falta un beacon, que es el
    // único que trae hop, padre anunciado y hora.
    void notePeerAlive(uint8_t from_id, uint32_t now_ms);

    // Caducidades de vecinos y rutas. Llamar periódicamente (~1 s).
    void tick(uint32_t now_ms);

    bool    hasParent() const { return parent_valid_; }
    uint8_t parentId()  const { return parent_id_; }

    // Distancia propia al gateway (hop del padre + 1). 0xFF si huérfano.
    uint8_t ownHop() const;

    // Resultado de las entregas propias, para invalidar al padre cuando
    // acumula parent_missed_frames fallos consecutivos (spec §2.2).
    void onDeliveryOk();
    void onDeliveryFail();

    // La parte propia ya ocupó el turno que abrió este anuncio.
    void consumeEcho(uint16_t seq) {
        if (echo_pending_ && echo_seq_ == seq) echo_pending_ = false;
    }

    // Al vencer el jitter se devuelve una sola vez el anuncio pendiente,
    // con su secuencia, TTL restante y marcas de tiempo originales.
    bool echoDue(uint32_t now_ms, uint16_t& seq_out, uint8_t& ttl_out,
                 uint32_t& epoch_out, uint32_t& sec_ts_out);

    const deviceid::Stamp& echoOrigin() const { return echo_origin_; }
    bool currentEcho(const uint8_t* uid, uint32_t boot, uint16_t seq, uint32_t now) const {
        return parent_valid_ && parent_id_ == echo_parent_ && echo_origin_.boot && boot == echo_origin_.boot &&
               seq == echo_seq_ && now - echo_received_ms_ < beacon_timeout_ms_ &&
               !std::memcmp(uid, echo_origin_.uid, sizeof(echo_origin_.uid));
    }

    // Ruta inversa: aprendida del uplink relayado, consultada al bajar ACKs.
    void learnRoute(uint8_t origin, uint8_t via, uint32_t now_ms);
    bool routeFor(uint8_t origin, uint8_t& via_out) const;
    void forgetReplacementPeer(uint8_t origin, uint32_t now_ms);

    bool hasDownstream(uint32_t now) const {
        for (const auto& n : neighbors_) {
            if (n.in_use && n.parent == self_id_ && !expired(n, now)) return true;
        }
        for (const auto& r : routes_) {
            if (r.in_use && r.via != parent_id_ && r.via != self_id_ && r.via != 255 &&
                now - r.last_ms < kRouteTtlMs) return true;
        }
        return false;
    }

    size_t neighborCount() const;

private:
    struct Neighbor {
        bool     in_use = false;
        uint8_t  id     = 0;
        uint8_t  hop    = 0;
        uint8_t  parent = 0;   // padre que anuncia el vecino (anti-bucle)
        int16_t  rssi   = -127;
        uint32_t last_ms = 0;
    };
    struct Route {
        bool     in_use  = false;
        uint8_t  origin  = 0;
        uint8_t  via     = 0;
        uint32_t last_ms = 0;
    };

    // Dimensiones para el banco del TFM (pocos nodos); ampliables.
    static constexpr size_t   kNeighborMax = 8;
    static constexpr size_t   kRouteMax    = 8;
    static constexpr uint32_t kRouteTtlMs  = 10UL * 60UL * 1000UL;

    // Jitter de re-emisión de beacon (spec §7.3).
    static constexpr uint32_t kEchoJitterMinMs = 100;
    static constexpr uint32_t kEchoJitterMaxMs = 400;

    Neighbor neighbors_[kNeighborMax];
    Route    routes_[kRouteMax];

    uint32_t beacon_timeout_ms_ = 90000;
    int16_t  parent_min_rssi_   = -100;
    uint8_t  hysteresis_db_     = 6;
    uint8_t  missed_limit_      = 3;
    bool     relay_enabled_     = false;

    bool    parent_valid_       = false;
    uint8_t parent_id_          = 0;
    uint8_t consecutive_fails_  = 0;

    // Eco de beacon pendiente y dedup (una re-emisión por seq).
    bool     echo_pending_    = false;
    uint16_t echo_seq_        = 0;
    uint8_t  echo_ttl_        = 0;
    uint32_t echo_epoch_      = 0;   // epoch del beacon original (v2.1)
    uint32_t echo_sec_ts_     = 0;   // sec_ts del sobre original (v2.2)
    uint32_t echo_due_ms_     = 0;
    deviceid::Stamp echo_origin_;
    uint8_t  echo_parent_ = 0;
    uint32_t echo_received_ms_ = 0;
    uint16_t recovery_seq_ = 0;
    uint32_t recovery_ms_ = 0;
    bool     recovery_pending_ = false;

    bool newerEcho(const deviceid::Stamp& root, uint16_t seq, uint32_t epoch, uint32_t now);

    Neighbor*       find(uint8_t id);
    const Neighbor* findConst(uint8_t id) const;
    Neighbor*       allocNeighbor();
    void            dropNeighbor(uint8_t id);
    bool            expired(const Neighbor& n, uint32_t now_ms) const;

    // Reevalúa el padre contra la tabla actual (adopción + histéresis).
    void reselectParent(uint32_t now_ms);

    // El id propio, necesario para la regla anti-bucle.
    uint8_t self_id_ = 0;
};
