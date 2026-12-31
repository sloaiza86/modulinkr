// ModuLinkr, motor de muestreo Modbus dirigido por el config.json
//
// Sustituye a la lectura cableada del XY-MD02: recorre los devices[] del
// config, lee cada uno una vez por ciclo de envío y mantiene un snapshot
// con el último valor de cada lectura ya convertido a unidad real (raw
// por scale mas offset, edge computing, node-config.md §5.3).
//
// AGRUPACIÓN DE TRANSACCIONES: con read_mode="grouped" (por defecto), las
// entradas de reads[] contiguas de un mismo dispositivo (misma función y
// direcciones consecutivas) se leen en UNA sola transacción Modbus,
// calculada al arrancar. Así el tráfico del bus reproduce el patrón del
// firmware previo al config (el XY-MD02: registros 1 y 2 en una petición),
// que operaba sin errores; las transacciones individuales encadenadas
// provocaban respuestas rezagadas del esclavo pisando la consulta
// siguiente (invalid_response, observado en banco el 10-jul-2026). La IMU
// WT901 (52, 53, 54) también colapsa en una única transacción de 3
// registros.
//
// Con read_mode="individual" (v2.3) NO se fusiona nada: cada read sale en
// su propia transacción, con inter_read_ms de respiro entre ellas. Útil
// para esclavos que no toleran lecturas de bloque. Soporta también coils
// (0x01) y discrete inputs (0x02): cada bit es un valor 0.0/1.0.
//
// MUESTREO EN LA VENTANA CALLADA: el sampler no corre libre; lo invoca
// fireLora justo ANTES de transmitir, cuando la radio lleva casi todo el
// ciclo sin actividad. El planificador desacoplado original quedaba en
// fase con el ciclo de envío (ambos relojes parten del boot) y cada
// lectura coincidía con el TX y su ACK: las interrupciones de la UART
// LoRa corrompían bytes del SoftwareSerial (observado en banco el
// 10-jul-2026, errores clavados en los segundos del tx). Este es el orden
// del firmware previo, probado limpio: leer, enviar, silencio.
//
// Se recorre el conjunto completo de lecturas tanto en el turno periódico
// como tras una escritura confirmada con lecturas asociadas.
//
// El snapshot conserva el ORDEN GLOBAL de reads[]: dispositivos en el
// orden del array devices[] y, dentro de cada uno, sus reads[] en orden.
// Ese mismo orden es el del payload TELEMETRY (frame-format.md §3.1).
//
// ESTADO POR READ (v3.2): el snapshot ya no es todo-o-nada. Cada read
// sale con su byte de estado (frame-format.md §3.1: nibble bajo estado
// de la transacción, nibble alto código de excepción Modbus) y, si su
// última transacción falló o el valor está rancio, el valor viaja como
// NaN. Así la trama TELEMETRY sale en cada ciclo y el gateway distingue
// "sensor desconectado" de "nodo muerto".

#pragma once

#include <Arduino.h>

#include "config.h"
#include "modbus.h"

class Sampler {
public:
    // Precalcula los grupos de lectura contiguos y programa los sondeos.
    void begin(ModbusRTU* bus, const cfg::Config* config);

    // Avanza un grupo cuando el bus está disponible. Devuelve true al
    // completar el ciclo y dejar el snapshot listo para transmitir.
    bool pollStep();
    bool cycleActive() const { return next_group_ != 0; }
    bool cycleFailed() const { return cycle_failed_; }

    // Copia el snapshot en el orden global de reads[] (v3.2). Siempre
    // completa: una lectura fallida o rancia sale como NaN y su byte de
    // estado en st_out (frame-format.md §3.1). Devuelve false solo si no
    // hay reads o no caben en max_values.
    bool snapshot(float* out, uint8_t* st_out, uint8_t max_values,
                  uint8_t& n_out, uint32_t now_ms) const;

    uint32_t okCount() const { return ok_count_; }
    uint32_t errCount() const { return err_count_; }

    // Evidencia de las transacciones del ciclo para MODBUS_DEBUG (v3.3),
    // seleccionada según el modo modbus.debug. Se llena durante el ciclo y la lee
    // main tras la TELEMETRY, emitiendo una trama por entrada.
    struct DebugTxn {
        uint8_t dev         = 0;
        uint8_t status_byte = 0;   // nibble bajo estado, alto excepción
        uint8_t req[8];
        uint8_t req_len     = 0;
        uint8_t resp[32];
        uint8_t resp_len    = 0;
        // Purga del cambio de sentido de esa transacción y acumulados del
        // bus desde el arranque (v3.4, frame-format.md §15.1). Viajan en la
        // trama para que el visor enseñe lo mismo que la consola del nodo.
        uint8_t  purged[4];
        uint8_t  purged_len   = 0;
        uint32_t purged_total = 0;
        uint32_t resync_total = 0;
    };
    uint8_t debugCount() const { return dbg_n_; }
    const DebugTxn& debugAt(uint8_t i) const { return dbg_[i]; }

    // Cuántas transacciones por ciclo de poll quedaron tras agrupar
    // (diagnóstico para el banner).
    uint8_t groupCount() const { return n_groups_; }

private:
    // Una posición por entrada global de reads[].
    struct Slot {
        float    value    = 0.0f;
        uint32_t fresh_ms = 0;      // millis() de la última lectura OK
        bool     ever_ok  = false;
        uint8_t  status   = 0;      // v3.2: byte de estado de la última
                                    // transacción que cubrió este read
                                    // (nibble bajo estado, alto excepción)
    };

    // Un grupo = una transacción Modbus que cubre 1..N reads contiguos
    // de un dispositivo.
    struct Group {
        uint8_t  dev        = 0;   // índice en cfg->devices[]
        uint8_t  first_read = 0;   // índice del primer read dentro del device
        uint8_t  n_reads    = 0;   // miembros contiguos
        uint16_t address    = 0;   // dirección inicial de la transacción
        uint8_t  n_regs     = 0;   // registros totales a pedir
        uint8_t  function   = 0;   // 0x03 o 0x04
    };

    ModbusRTU*         bus_ = nullptr;
    const cfg::Config* cfg_ = nullptr;

    Slot     slots_[cfg::kMaxReadsTotal];
    Group    groups_[cfg::kMaxReadsTotal];   // peor caso: un grupo por read
    uint8_t  n_groups_ = 0;
    uint8_t  next_group_ = 0;
    bool     cycle_failed_ = false;

    uint32_t ok_count_  = 0;
    uint32_t err_count_ = 0;

    // Debug Modbus (v3.3): modo y buffer de evidencia del ciclo.
    cfg::ModbusDebug dbg_mode_ = cfg::ModbusDebug::OFF;
    DebugTxn dbg_[cfg::kMaxReadsTotal];
    uint8_t  dbg_n_ = 0;

    // Registra la evidencia de un grupo en el buffer del ciclo según el
    // modo (última vs cada, solo fallidas vs todas). `failed` indica si la
    // transacción falló; toma los bytes de bus_->lastTxn().
    void captureDebug(uint8_t dev, uint8_t status_byte, bool failed);

    // Índice global del read `r` del device `d` en el snapshot.
    uint8_t globalIndex(uint8_t d, uint8_t r) const;

    // Ejecuta la transacción de un grupo y actualiza los slots de sus
    // miembros. Devuelve true si la transacción fue OK.
    bool readGroup(const Group& g, uint32_t now_ms);

    // Convierte los registros crudos de una lectura a unidad real.
    static float convert(const cfg::ReadDef& rd, const uint16_t* regs);

    // Ensambla el valor crudo multi-registro según byte_order (§5.6.1).
    static uint32_t assemble32(uint16_t reg0, uint16_t reg1, cfg::ByteOrder order);
};
