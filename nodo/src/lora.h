// ModuLinkr, driver LoRa P2P sobre el STM32WLE5 del Atom DTU LoRaWAN
//
// Inicialización y recuperación mediante comandos AT con diagnóstico por etapa.
// Las respuestas de arranque se leen con un plazo máximo; la recepción y
// transmisión de datos usan el lector no bloqueante de poll().
//
// Este driver escribe el comando AT+PSEND directamente (no bloqueante) y
// lee las líneas "+EVT:RXP2P:rssi:snr:HEX" de la UART en poll(),
// decodificando el hex a bytes sin pérdida. El resultado del envío es
// asíncrono: los errores que el módulo reporte por UART se acumulan en
// txErrors().

#pragma once

#include <Arduino.h>
#include <mbedtls/ccm.h>
#include "protocol.h"
#include "direct_register_window.h"
#include "relay_register_window.h"
#include "register_parent_progress.h"
#include "device_identity.h"
#include "gateway_recovery_radio.h"
#include "health.h"

class LoraP2P {
public:
    enum class Status : uint8_t {
        OK = 0,
        NOT_INITIALIZED,
        INIT_FAILED,
        CONFIG_FAILED,
        TX_FAILED,
        INVALID_ARGS,
        REGISTER_BACKOFF,
    };

    // Trama entrante ya validada (longitud, CRC, schema major, network_id;
    // con security ON, además MIC verificado, payload DESCIFRADO y frescura
    // de tramas de control comprobada, frame-format.md §14.6).
    struct RxFrame {
        deviceid::Stamp identity;
        uint8_t dest_uid[6] = {};
        uint8_t tx_uid[6] = {};
        uint32_t tx_boot = 0;
        uint32_t tx_counter = 0;
        uint32_t received_ms = 0;
        bool gateway_recovery_operational = false;
        uint8_t  network_id;
        uint8_t  hop_src;
        uint8_t  hop_dst;
        uint8_t  origin_id;
        uint8_t  dest_id;
        uint16_t seq;
        uint8_t  frame_type;
        uint8_t  ttl;
        uint8_t  payload_length;
        uint8_t  payload[protocol::kMaxPayload];
        uint32_t sec_ts;   // sobre v2.2; 0 con security OFF. Necesario para
                           // re-cifrar en relay/eco con el nonce correcto.
        int16_t  rssi;
        int8_t   snr;
    };

    // Inicializa el módulo en modo P2P TX+RX.
    //   uart            UART al STM32WLE5 (Serial1 en el Atom DTU).
    //   rx_pin, tx_pin  GPIOs del ESP32 conectados al módulo.
    //   region          Región que delimita el canal completo.
    //   freq_hz         Frecuencia central del canal P2P.
    //   sf              Spreading factor 7..12.
    //   bw_khz          Ancho de banda en kHz: 125, 250 o 500.
    //   cr_index        Coding rate como índice RAK3172: 0=4/5 .. 3=4/8.
    //   tx_power_dbm    Potencia de salida en dBm.
    //   network_id      Identificador del despliegue (1-254).
    //   node_id         Identificador propio (1-254).
    //   ttl             TTL inicial de las tramas propias (lora.max_ttl).
    bool begin(HardwareSerial& uart,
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
               uint8_t ttl);

    bool isReady() const { return initialized_; }
    void setSampleIdentity(const deviceid::Stamp& stamp) { sample_identity_=stamp; sample_override_=true; }

    using TelemetryTxCallback = bool (*)(uint16_t seq, uint8_t dest, uint32_t boot, uint32_t ts,
                                        const uint8_t* sample_uid, const uint8_t* responder_uid, uint32_t at_ms, bool sent);
    uint32_t releaseAckGuard(const RxFrame& ack, uint16_t seq, uint32_t boot, uint32_t ts);
    bool independentHold(uint32_t now) const {
        return hold_until_ms_ && static_cast<int32_t>(now - hold_until_ms_) < 0;
    }
    bool otherQueueHeld() const;
    using EchoCheck = bool (*)(const uint8_t* uid, uint32_t boot, uint16_t seq, uint32_t now);
    void setEchoCheck(EchoCheck check) { echo_check_ = check; }
    using GatewayHopsCallback = uint8_t (*)(uint8_t parent);
    void setGatewayHopsCallback(GatewayHopsCallback callback) { gateway_hops_callback_ = callback; }
    uint32_t currentAckWindowMs() const { return ack_guard_duration_ms_; }
    RelayRegisterWindow relayRegisterWindow;
    RegisterParentProgress registerParentProgress;
    bool cancelBusyRegister(uint8_t parent, uint8_t fragment) {
        if (!tx_in_flight_ || !busy_retry_pending_ || tx_uncertain_ || register_tx_fragment_ != fragment ||
            !slowChildRegister(last_tx_, last_tx_len_) || last_tx_[protocol::kOffHopDst] != parent) return false;
        // El CAD descartó este PSEND sin emitir. La siguiente admisión conserva su propio ticket.
        register_tx_fragment_ = UINT8_MAX;
        releaseInFlight();
        return true;
    }
    using RegisterTxCallback = void (*)(uint8_t fragment, uint8_t parent, uint32_t at_ms, bool sent);
    void setRegisterTxCallback(RegisterTxCallback callback) { register_tx_callback_ = callback; }
    // Solo telemetría propia: DONE inicia el plazo de ACK y su guarda.
    void setTelemetryTxCallback(TelemetryTxCallback callback, uint32_t ack_guard_ms) {
        telemetry_tx_callback_ = callback;
        ack_guard_ms_ = ack_guard_ms;
    }

    // Seguridad de la interfaz aire (v2.2, frame-format.md §14). Llamar
    // tras begin() con los valores del config. Con enabled == true toda
    // trama emitida viaja cifrada y autenticada (AES-CCM, MIC de 4 B) y
    // toda trama recibida sin sobre válido se descarta. Ajuste de TODA la
    // red: sin modo mixto.
    void setSecurity(bool enabled, const uint8_t key[protocol::kKeyBytes]);
    bool securityEnabled() const { return sec_enabled_; }
    void setFirmwareOnly(bool active) {
        firmware_only_ = active;
        if (active) setRootBeaconRelay(false);
    }
    void setRootBeaconRelay(bool active) {
        root_beacon_relay_ = active;
        if (!active) {
            relay_echo_len_ = 0;
            if (relay_register_.len && !relay_register_.in_flight) {
                relay_register_.len = 0;
                ++tx_dropped_;
            }
        }
    }

    // Versión de firmware RUI3 del RAK3172, leída en begin() con AT+VER=?.
    // Sirve para saber si el modulo soporta CAD/LBT en P2P (AT+CAD existe
    // desde RUI3 V4.0.6). "desconocida" si el modulo no respondio.
    const char* firmwareVersion() const { return fw_version_; }

    // true si el modulo aceptó AT+CAD=1 en begin() (LBT por CAD activo).
    bool cadEnabled() const { return cad_ok_; }

    // Veces que el CAD reportó el canal ocupado (AT_BUSY_ERROR): indicador
    // de contención del medio para el análisis MAC.
    uint32_t busyEvents() const { return busy_events_; }

    // Se comparan las órdenes AT+PSEND con las respuestas del módulo.
    // Una escritura por la UART solo confirma que se envió la orden.
    uint32_t txPsend() const { return tx_psend_; }

    // Eventos TXP2P DONE recibidos: tramas que salieron al aire de verdad.
    uint32_t txDone() const { return tx_done_; }

    // Se conservan el motivo, las confirmaciones pendientes y el tiempo
    // desde el último TXP2P DONE al detectar un fallo de transmisión.
    const char* muteWhy()      const { return mute_reason_; }
    uint8_t     mutePending()  const { return mute_pend_; }
    uint32_t    muteSinceDoneMs() const { return mute_since_done_ms_; }

    // Escrituras descartadas por cola de transmisión llena.
    uint32_t txDropped() const { return tx_dropped_; }

    // Escrituras en vuelo que agotaron su margen sin TXP2P DONE.
    uint32_t txTimeouts() const { return tx_timeouts_; }

    // Tramas esperando turno en la cola de transmisión.
    uint8_t txQueued() const { return static_cast<uint8_t>(txq_count_ + (relay_ack_len_ != 0) + (relay_sample_.len != 0) + (relay_echo_len_ != 0) + relayRegisterWaiting()); }
    bool canSendImmediately() const {
        return initialized_ && !firmware_only_ && !tx_uncertain_ && !tx_in_flight_ &&
               !txQueued() && !queueHeld();
    }
    bool canSendReservedFirmware() const {
        // Misma guarda de recepción de 60 ms que en el Gateway, desde el final real del envío.
        return initialized_ && firmware_only_ && !tx_uncertain_ && !tx_in_flight_ &&
               !txQueued() && !queueHeld() && millis() - last_done_ms_ >= 60;
    }
    bool canSendRawReady() const {
        return initialized_ && !firmware_only_ && !tx_uncertain_ && !tx_in_flight_ &&
               txQueued() == relayRegisterWaiting() && !queueHeld();
    }
    bool modbusWindow(uint32_t now) const {
        return txQueued() == relayRegisterWaiting() && (!last_gateway_hops_ || !ackGuardRemaining(now)) && radioIdleForModbus(now);
    }
    bool modbusSamplingWindow(uint32_t now, bool cycle_active = true) const {
        if (!cycle_active) return !last_gateway_hops_ || !ackGuardRemaining(now);
        // Una cola retenida por difusión no impide medir. Solo se protege el ACK en curso.
        return ackGuardRemaining(now) == 0 && radioIdleForModbus(now);
    }
    bool rawReceiveTurn(uint32_t now) {
        if (raw_listening_ && now - raw_ready_done_ms_ >= protocol::kRawListenMs)
            raw_listening_ = false;
        return raw_listening_ || (tx_in_flight_ && lastTxIsRawReady());
    }

    // Retiene la cola durante `ms` a partir de ahora: nada sale al aire en
    // esa ventana, ni siquiera con el módulo libre.
    //
    // Se usa tras emitir una trama que espera ACK. Una radio que transmite
    // no puede recibir, así que cualquier envío pegado a la telemetría se
    // lleva por delante su confirmación y obliga a retransmitir. Medido en
    // banco el 29-jul-2026: con modbus.debug en modo all_* se perdía el ACK
    // de TODAS las muestras, y al apagarlo el fallo persistía en los ciclos
    // en los que la trama NODE_HEALTH coincidía con el envío. El ACK del
    // gateway tarda unos 220 ms, así que una ventana de guarda del orden de
    // medio segundo lo cubre con holgura.
    //
    // La retención vive aquí y no en los llamantes a propósito: así cubre
    // cualquier trama, incluidas las que se añadan más adelante, en vez de
    // depender de acordarse de gatear cada emisión nueva.
    void holdQueue(uint32_t ms);

    // La falta de recepción puede indicar un fallo del receptor o que el
    // Gateway está fuera de alcance. Se limita la recuperación en main.cpp.
    bool     rxSilent() const { return rx_silent_; }

    // Se esperan dos intervalos de mesh.beacon_timeout_ms sin recibir tramas.
    void     setRxSilenceWindow(uint32_t ms) { rx_silence_ms_ = ms ? ms : kRxSilenceDefaultMs; }
    uint32_t rxSilenceWindow() const { return rx_silence_ms_; }

    // Radio en falta por cualquiera de los dos lados.
    bool radioFaulted() const { return mute_flagged_ || rx_silent_; }
    bool transmissionSuspended() const { return tx_uncertain_; }

    // El ESP32 solo controla el STM32WLE5 por UART. En main.cpp se decide
    // cuándo pasar al siguiente nivel de recuperación.

    // Nivel 1: recupera la UART y reaplica los parámetros guardados.
    bool reinitRadio();

    // Nivel 2: solicita un reset comprobado y reaplica la configuración.
    bool resetModule();

    // Detiene RX y confirma la respuesta AT antes del reinicio OTA del ESP32.
    // Un resultado false impide seleccionar la nueva partición de arranque.
    bool prepareForRestart();

    // Da por buena la radio y reabre las ventanas de los dos detectores.
    void clearFaults();

    // Resultado del último sondeo AT hecho dentro de reinitRadio: true si el
    // módulo respondió OK al sondeo por la UART.
    bool lastProbeOk() const { return probe_ok_; }
    bool lastProbeAttempted() const { return probe_attempted_; }
    health::ResetOutcome lastResetOutcome() const { return reset_outcome_; }
    uint32_t observedRadioBoots() const { return observed_radio_boots_; }

    // Construye una trama TELEMETRY v3.2 y la emite hacia el padre.
    //   seq       Número de secuencia (lo gestiona el llamante; los
    //             reintentos reutilizan el mismo seq).
    //   ts        Epoch de captura (uint32, 0 = sin hora). Va al inicio
    //             del payload (frame-format.md §3.1). El llamante debe
    //             pasar EL MISMO ts en los reintentos (inmutabilidad).
    //   values    Array de float32 en el orden de reads[] del config
    //             (NaN = lectura fallida, v3.2).
    //   st        Byte de estado por read (frame-format.md §3.1); van al
    //             final del payload. Mismo orden y longitud que values.
    //   n_values  Cuántos valores.
    //   hop_dst   Primer salto: el padre elegido por la capa mesh
    //             (0xFF cuando el padre es el propio gateway).
    // El destino final (dest_id) es siempre el gateway.
    Status sendTelemetry(uint16_t seq, uint32_t ts,
                         const float* values, const uint8_t* st,
                         uint8_t n_values, uint8_t hop_dst);

    // Reenvía una trama ajena (relay, spec §2.3 y §2.4): reescribe
    // hop_src con el id propio, hop_dst con el salto indicado, decrementa
    // ttl y recalcula el CRC. Los campos inmutables y el payload viajan
    // intactos extremo a extremo; con security ON el payload se RE-CIFRA
    // con el nonce de este salto (hop_src propio + sec_ts original, spec
    // §14.2). Devuelve INVALID_ARGS si el ttl ya está agotado.
    Status forwardFrame(const RxFrame& f, uint8_t new_hop_dst);

    // Re-emite un beacon del gateway (spec §7.3): mismo seq y origen
    // gateway, hop_src propio, hop_count y padre propios en el payload,
    // ttl ya decrementado por el llamante y el epoch ORIGINAL del gateway
    // (v2.1, §7.2: el re-emisor no lo reescribe). sec_ts: el del beacon
    // original (v2.2; ignorado con security OFF).
    Status sendBeaconEcho(uint16_t beacon_seq, uint8_t own_hop,
                          uint8_t own_parent, uint8_t ttl, uint32_t epoch,
                          uint32_t sec_ts, const deviceid::Stamp& root);

    // Registro del nodo (v2.1, spec §13.2): un fragmento del catálogo
    // hacia el gateway vía el padre. seq fijo a 0 (fuera de la dedup de
    // datos); el WELCOME hace de confirmación.
    Status sendNodeRegister(uint8_t hop_dst, uint8_t frag_idx,
                            uint8_t frag_total,
                            const uint8_t* frag, uint8_t frag_len);

    // ----- Fallback NB-IoT (frame-format.md §8) -----

    // Telemetría en custodia: mismo formato que sendTelemetry (ts incluido)
    // con el camino seleccionado hasta el supernodo y la traza de §23.
    Status sendTelemetryCustody(uint16_t seq, uint32_t ts,
                                const float* values, const uint8_t* st,
                                uint8_t n_values, uint8_t sn_id, const uint8_t* path = nullptr, uint8_t path_len = 0);

    // MODBUS_DEBUG v3.4 (frame-format.md §15): una transacción Modbus en
    // crudo, hacia el gateway vía el padre. Best-effort como el HEARTBEAT:
    // sin ACK, sin reintentos, sin cola de pendientes.
    //   purged        Bytes fantasma descartados antes de esa transacción.
    //   purged_total  Acumulado de bytes purgados desde el arranque.
    //   resync_total  Acumulado de resincronizaciones desde el arranque.
    // Los tres se añaden en v3.4 para que el visor enseñe lo mismo que la
    // consola del nodo, que era información que solo existía por USB.
    Status sendModbusDebug(uint16_t seq, uint8_t dev_index, uint8_t status,
                           const uint8_t* req, uint8_t req_len,
                           const uint8_t* resp, uint8_t resp_len,
                           const uint8_t* purged, uint8_t purged_len,
                           uint32_t purged_total, uint32_t resync_total,
                           uint8_t hop_dst);

    // ----- Canal de configuración remota (v3.5, frame-format.md §17) -----

    // CONFIG_ACK: mapa de los fragmentos ya recibidos de una transferencia.
    // Con un solo mapa el emisor sabe exactamente qué reenviar, sin tener
    // que confirmar fragmento a fragmento ni deducirlo por ausencias.
    Status sendConfigAck(uint16_t seq, uint8_t hop_dst,
                         uint32_t xfer_id, uint8_t frag_total, uint32_t mask);

    // CONFIG_DATA: un fragmento del config.json propio, en respuesta a un
    // CONFIG_GET. Mismo troceado que la escritura pero en sentido contrario,
    // así que el gateway reensambla con la misma lógica.
    Status sendConfigData(uint16_t seq, uint8_t hop_dst, uint32_t req_id,
                          uint8_t frag_idx, uint8_t frag_total,
                          uint16_t offset, const uint8_t* data, uint8_t len);

    // CONFIG_RESULT: veredicto de un COMMIT. `detail` es texto opcional con
    // el motivo del rechazo (el mismo que da la validación del config), que
    // el visor muestra tal cual; se trunca si no cabe.
    Status sendConfigResult(uint16_t seq, uint8_t hop_dst,
                            uint32_t xfer_id, uint8_t status,
                            const char* detail);

    // ----- Actualización de firmware (v3.7, frame-format.md §18) -----

    // Respuesta a una oferta dirigida; written se mantiene en cero.
    Status sendFwStatus(uint16_t seq, uint8_t hop_dst, uint32_t xfer_id,
                        uint32_t written, uint8_t state);

    // Respuesta al sondeo de disponibilidad (§22.2): la petición que se
    // contesta, si se puede o no, y por qué no cuando no.
    Status sendNodePong(uint16_t seq, uint8_t hop_dst, uint16_t req_id,
                        uint8_t verdict, uint8_t reason);

    // Mapa de originales recibidos, repartido entre varias tramas (§20.9).
    Status sendFwBcastMap(uint16_t seq, uint8_t hop_dst, uint32_t xfer_id,
                          uint8_t part, uint8_t parts,
                          const uint8_t* bits, size_t len);

    // FW_RESULT: veredicto tras instalar. Lo emite la imagen nueva cuando se
    // confirma, o la anterior cuando la reversión la devuelve al mando.
    Status sendFwResult(uint16_t seq, uint8_t hop_dst, uint32_t xfer_id,
                        uint8_t status, const char* detail);

    // HEARTBEAT v3.1 (frame-format.md §6): diagnóstico periódico sin ACK
    // con el contador de aire acumulado (duty cycle medido en el
    // transmisor, EN 300 220-1).
    // El supernodo añade su estado NB-IoT/MQTT al heartbeat (frame-format.md
    // §6): nb_present=true suma 2 bytes (nb_flags, csq) tras el tx_ms.
    Status sendHeartbeat(uint16_t seq, uint32_t tx_ms, uint8_t hop_dst,
                         bool nb_present = false, uint8_t nb_flags = 0,
                         uint8_t csq = 0xFF);

    // NODE_HEALTH v3.3 (frame-format.md §16): estado de la radio del nodo,
    // hacia el gateway vía el padre. Best-effort como el HEARTBEAT, porque la
    // cola de pendientes solo sabe reconstruir tramas TELEMETRY; el evento
    // interesa justo cuando el enlace va mal, así que main.cpp compensa
    // repitiendo la emisión unas cuantas veces espaciadas.
    //   fault         Motivo del último fallo (health::Fault).
    //   reset_reason  Causa del último arranque (esp_reset_reason).
    //   boots         Arranques acumulados.
    //   l1..l4        Recuperaciones ejecutadas por nivel.
    //   mb_debug_mode Modo de depuración Modbus vigente (cfg::ModbusDebug),
    //                 añadido en v3.4. Viaja aquí porque un cambio de config
    //                 reinicia el nodo, así que esta trama siempre lleva el
    //                 modo actual, incluido `off`, que es lo que permite al
    //                 visor distinguir un bus limpio de una traza apagada.
    Status sendNodeHealth(uint16_t seq, uint8_t hop_dst,
                          uint8_t fault, uint8_t reset_reason,
                          uint16_t boots,
                          uint16_t l1, uint16_t l2, uint16_t l3, uint16_t l4,
                          uint8_t mb_debug_mode, uint32_t counters_since,
                          const health::RadioRecovery& recovery,
                          const health::RadioObservations& observations);

    // Tiempo de aire de la última trama emitida, en ms. Sirve para espaciar
    // ráfagas propias según el ciclo de trabajo sin recalcular el ToA fuera.
    uint32_t lastFrameAirtimeMs() const {
        return last_tx_len_ > 0 ? airtimeMs(last_tx_len_) : 100;
    }

    // Milisegundos de aire acumulados desde el boot (suma del ToA de cada
    // trama realmente transmitida, contada en el evento TXP2P DONE; los
    // intentos abortados por CAD ocupado no ocupan aire y no cuentan).
    uint32_t txAirtimeMs() const { return tx_air_ms_; }
    uint32_t frameAirtimeMs(size_t length) const { return airtimeMs(length); }
    bool directRegisterBackoffDue(uint32_t now) const { return direct_register_window_.backoffDue(now); }
    void clearDirectRegisterBackoff() { direct_register_window_.clearBackoff(); }
    bool directRegisterContention() const { return sf_ == 12 && !firmware_only_; }
    void noteRegisterRound(uint8_t parent, uint32_t now) {
        if (parent == protocol::kAddrGateway && directRegisterContention()) direct_register_window_.noteContender(now);
    }
    bool openDirectRecovery(uint32_t now) {
        if (!directRegisterContention() || !direct_register_window_.freshRecoveryRoot(now) || !canSendImmediately()) return false;
        const uint32_t max_air = slowRegisterAirtime();
        const size_t overhead = sec_enabled_ ? protocol::kSecOverhead : protocol::kOverhead;
        // La parte propia puede completar la ronda: se incluye la escucha de WELCOME antes
        // del eco, además de la parte del hijo y del siguiente anuncio de la raíz.
        const uint32_t shared_turn_ms = 2 * max_air + 2 * airtimeMs(overhead + 7) + airtimeMs(overhead + 5)
            + protocol::kGatewayReplyMarginMs + kRegisterTickMs + 3 * kRegisterCadMarginMs;
        return max_air && direct_register_window_.openRecovery(now, shared_turn_ms);
    }
    uint32_t directTrialPeriodMs() const {
        return direct_register_window_.periodFor(registerParentProgress.gatewaySession(protocol::kAddrGateway));
    }

    // Oferta de salida celular, respuesta unicast a un SN_REQUEST.
    //   quality      CSQ crudo 0-31, 0xFF desconocida.
    //   queue_space  muestras que se pueden aceptar (saturando a 255).
    //   epoch        hora UTC del supernodo (v2.3, 4 B LE); 0 si aún no la
    //                tiene. El nodo huérfano la usa para sincronizar su
    //                reloj sin gateway (payload SN_OFFER pasa de 2 a 6 B).
    Status sendSnOffer(uint8_t requester, uint16_t seq,
                       uint8_t quality, uint8_t queue_space, uint32_t epoch);

    // Tramas de recorrido y descubrimiento de §23.
    Status sendRoute(uint8_t hop, uint8_t dest, uint16_t seq, uint8_t type,
                     const uint8_t* payload, uint8_t len, uint8_t ttl = 0) {
        return buildAndSend(hop, node_id_, dest, seq, type, ttl ? ttl : ttl_, payload, len);
    }

    // La custodia devuelve el ACK por el vecino del último salto recibido.
    Status sendAck(uint8_t dest, uint16_t own_seq,
                   uint16_t ack_seq, uint8_t status, uint8_t via = 0, uint32_t boot = 0, uint32_t ts = 0);

    // Lee la UART sin bloquear y acumula tramas entrantes válidas.
    // Llamar en cada vuelta del loop().
    void poll();

    // Extrae la trama validada más antigua. Devuelve false si no hay.
    bool readFrame(RxFrame& out);
    bool configureReplacementTransport(const uint8_t* gateway_uid, bool candidate);
    bool selectReplacementParent(const RxFrame& beacon);
    bool readReplacementFrame(RxFrame& out);
    Status sendReplacementFrame(uint8_t hop_dst, uint16_t seq, const uint8_t* payload, uint8_t length);
    Status forwardReplacementFrame(const RxFrame& frame, uint8_t hop_dst);

    bool readGatewayRecoveryFrame(RxFrame& out);
    // La aplicación verifica firma, despliegue y vigencia antes de autorizar la ruta.
    bool approveGatewayRecoveryInvitation(const RxFrame& frame, uint32_t expires_ms);
    Status sendGatewayRecoveryChallenge(uint16_t seq, const uint8_t* payload, uint8_t length);
    Status forwardGatewayRecoveryFrame(const RxFrame& frame, bool operational = false);
    bool retainGatewayRecoveryKey();
    bool restoreGatewayRecoveryKey(const uint8_t* key, const gateway_recovery_radio::Operation& operation,
                                   uint32_t generation, uint32_t expires_ms);
    bool rearmGatewayRecoveryRelay(const uint8_t* previous_key, const RxFrame& verified_invitation, uint32_t expires_ms);
    void clearGatewayRecoveryTransport();

    // Contadores de diagnóstico.
    uint32_t rxValid() const { return rx_valid_; }
    uint32_t rxDiscarded() const { return rx_discarded_; }
    uint32_t txErrors() const { return tx_errors_; }  // errores asíncronos del módulo
    uint32_t rxMicFail() const { return rx_mic_fail_; }  // MIC inválido (v2.2)
    uint32_t rxStale() const { return rx_stale_; }       // control fuera de frescura (v2.2)
    uint32_t rxResync() const { return rx_resync_; }     // beacons admitidos para salir del encierro

    static const char* statusToString(Status s);

    // Capacidad del búfer de codificación. La configuración y la ruta
    // limitan cada muestra a ocho lecturas, con un byte de estado por valor.
    static constexpr uint8_t kMaxValues = 56;

private:
    HardwareSerial* uart_ = nullptr;
    bool initialized_ = false;

    deviceid::Stamp sample_identity_;
    bool sample_override_ = false;
    uint8_t network_id_ = 0;
    uint8_t node_id_    = 0;
    uint8_t ttl_        = 1;

    // Versión de firmware RUI3 leída en begin() (AT+VER=?).
    char fw_version_[64] = {0};

    // LBT por CAD (mac.md §4.3). cad_ok_: el módulo aceptó AT+CAD=1.
    bool cad_ok_ = false;

    // BUSY deja pendiente el envío local. El registro y el eco en un enlace
    // lento esperan suficiente tiempo para recibir la trama que ocupa el canal.
    static constexpr uint8_t  kBusyMaxTries  = 3;
    static constexpr uint32_t kBusyBackoffMs = 60;   // base del reintento rápido
    static constexpr uint32_t kBusyJitterMs  = 60;   // jitter añadido
    uint8_t  last_tx_[protocol::kOverhead + protocol::kMaxPayload];
    size_t   last_tx_len_ = 0;
    uint32_t last_sample_ts_ = 0;
    GatewayHopsCallback gateway_hops_callback_ = nullptr;
    uint8_t last_gateway_hops_ = 0;
    bool last_relay_sample_sent_ = false;
    uint8_t gatewayHops(const uint8_t* frame, size_t len) const;
    uint32_t gatewayAckWait(size_t len, uint8_t hops) const;
    bool ackMatchesLastSample(const RxFrame& ack, uint16_t seq, uint32_t boot, uint32_t ts) const;
    Status sendRelaySample(const RxFrame& received, const uint8_t* frame, size_t len, uint32_t sample_ts);
    Status sendRelayAck(const RxFrame& ack, const uint8_t* frame, size_t len);
    static constexpr size_t kAckPayloadBytes = 11;
    uint8_t relay_ack_[protocol::kSecOverhead + kAckPayloadBytes];
    uint8_t relay_ack_len_ = 0;
    uint32_t ack_guard_duration_ms_ = 0;
    bool ack_guard_active_ = false;
    uint32_t ack_guard_started_ms_ = 0;
    uint32_t ackGuardRemaining(uint32_t now) const;
    uint32_t raw_ready_done_ms_ = 0;
    bool     raw_listening_ = false;
    bool lastTxIsRawReady() const {
        return last_tx_len_ >= protocol::kHeaderBytes &&
               last_tx_[protocol::kOffFrameType] == protocol::kFrameModbusRawReady &&
               last_tx_[protocol::kOffOriginId] == node_id_ &&
               last_tx_[protocol::kOffHopDst] == protocol::kAddrGateway &&
               last_tx_[protocol::kOffDestId] == protocol::kAddrGateway;
    }
    uint32_t busy_at_ms_ = 0;
    bool busy_retry_pending_ = false;
    bool psend_ok_seen_ = false;
    // El plazo del hijo arranca en el DONE real del eco o del reenvío del catálogo.
    uint32_t relay_listen_start_ms_ = 0;
    uint32_t relay_listen_ms_ = 0;
    static constexpr uint32_t kRegisterTickMs = 1000;
    // El CAD del RAK tardó hasta 585 ms a SF12 en el banco. Se dejan 200 ms adicionales.
    static constexpr uint32_t kRegisterCadMarginMs = 800;
    uint32_t slowRegisterAirtime() const {
        const uint32_t duration = airtimeMs(protocol::kSecOverhead + protocol::kMaxPayloadSecure);
        return duration > kRegisterTickMs ? duration : 0;
    }
    bool relayListenActive(uint32_t now) const {
        return now - relay_listen_start_ms_ < relay_listen_ms_;
    }
    bool isRelayEcho(const uint8_t* frame, size_t len) const {
        return len >= protocol::kHeaderBytes && frame[protocol::kOffFrameType] == protocol::kFrameBeacon &&
               frame[protocol::kOffHopSrc] == node_id_ && frame[protocol::kOffOriginId] == protocol::kAddrGateway &&
               frame[protocol::kOffHopDst] == protocol::kAddrBroadcast && frame[protocol::kOffDestId] == protocol::kAddrBroadcast;
    }
    bool isForwardedRegister(const uint8_t* frame, size_t len) const {
        return len >= protocol::kHeaderBytes && frame[protocol::kOffFrameType] == protocol::kFrameNodeRegister &&
               frame[protocol::kOffHopSrc] == node_id_ && frame[protocol::kOffOriginId] != node_id_ &&
               frame[protocol::kOffDestId] == protocol::kAddrGateway;
    }
    uint8_t  busy_tries_  = 0;   // reintentos rápidos consumidos para last_tx_
    uint32_t busy_events_ = 0;   // total de AT_BUSY_ERROR observados

    // ----- Detección de fallos de transmisión -----
    // psend_no_done_ cuenta las escrituras que siguen esperando su TXP2P
    // DONE: sube en writePsend y baja con el DONE, con el BUSY (la trama no
    // llegó a salir) y con el ERROR (el módulo ya respondió). Cero significa
    // que no hay nada pendiente de confirmar.
    static constexpr uint8_t  kMuteThreshold = 5;      // escrituras sin confirmar
    static constexpr uint32_t kMuteTimeoutMs = 30000;  // silencio con envíos en espera
    uint32_t tx_psend_      = 0;
    uint32_t tx_done_       = 0;
    uint8_t  psend_no_done_ = 0;   // satura en 255
    uint32_t last_done_ms_  = 0;   // millis() del último TXP2P DONE
    uint32_t last_psend_ms_ = 0;   // millis() de la última escritura
    bool     mute_flagged_  = false;
    uint32_t oldest_pending_ms_ = 0;   // millis() de la escritura más antigua sin confirmar
    const char* mute_reason_ = "";   // criterio de la última vez que saltó
    uint8_t  mute_pend_      = 0;    // psend_no_done_ en ese instante
    uint32_t mute_since_done_ms_ = 0;

    // Reevalúa la sospecha de radio muda. La llama poll() en cada vuelta.
    void checkMute();
    void recordMute(const char* reason);

    // Si no se configura otra ventana, se esperan dos intervalos de
    // 90 s sin recibir tramas antes de comprobar el estado del receptor.
    static constexpr uint32_t kRxSilenceDefaultMs = 180000;
    uint32_t rx_silence_ms_ = kRxSilenceDefaultMs;
    bool     probe_ok_      = false;   // último sondeo AT de reinitRadio
    bool     probe_attempted_ = false;
    static constexpr uint32_t kResetSettleMs  = 2000;   // arranque tras ATZ
    uint32_t last_rx_ms_        = 0;
    uint32_t psend_at_last_rx_  = 0;  // tx_psend_ en la última recepción
    bool     rx_silent_         = false;
    void checkRxSilence();

    // Parámetros de begin() retenidos para poder repetirla en la escalera.
    int8_t        rx_pin_  = -1;
    int8_t        tx_pin_  = -1;
    unsigned long freq_hz_ = 0;
    uint8_t       tx_dbm_  = 0;

    // Aplica la configuración de radio al módulo. La usan begin() y L2.
    bool applyRadioConfig();
    bool radioCommand(const char* stage, const char* command, uint32_t timeout_ms, bool required = true);
    bool synchronizeModule();
    bool stopReception(const char* stage);
    bool softReset();
    bool observeBootBanner(const char* line, const char* stage);
    void observeDiscardedByte(char byte, const char* stage);
    int8_t work_mode_ = -1;
    bool reset_attempted_ = false;
    uint32_t last_reset_ms_ = 0;
    health::ResetOutcome reset_outcome_ = health::ResetOutcome::None;
    bool reset_banner_pending_ = false;
    bool configured_once_ = false;
    uint32_t last_boot_banner_ms_ = 0;
    uint32_t observed_radio_boots_ = 0;

    // Vacía la cola de transmisión contabilizando lo que se pierde.
    void discardTxQueue();

    // ----- Serialización de las escrituras al módulo -----
    //
    // El RAK3172 se traga en silencio un AT+PSEND emitido mientras está
    // transmitiendo: no responde ni DONE, ni ERROR, ni BUSY. Con la
    // TELEMETRY y la MODBUS_DEBUG saliendo del mismo ciclo con 12 ms de
    // separación y entre 60 y 100 ms de aire por delante, se perdía una
    // trama por ciclo sin rastro en los contadores (28-jul-2026, con
    // modbus.debug en modo all_*). Solo puede haber una escritura en vuelo;
    // las demás esperan en cola hasta su DONE.
    static constexpr size_t kTxQueue = 4;
    struct TxSlot {
        uint8_t buf[protocol::kOverhead + protocol::kMaxPayload];
        size_t  len = 0;
        uint32_t sample_ts = 0;
        uint8_t gateway_hops = 0;
    };
    // Una muestra recién recibida durante la escucha del registro puede
    // esperar una guarda independiente aunque la FIFO ordinaria esté llena.
    TxSlot   relay_sample_ = {};
    bool     relay_priority_tx_ = false;
    enum class EchoTurn { Ready, Wait, Obsolete };
    EchoCheck echo_check_ = nullptr;
    EchoTurn echoTurn(const uint8_t* frame, size_t len, uint32_t now) const;
    void discardObsoleteEchoes(uint32_t now);
    bool root_beacon_relay_ = false;
    uint8_t relay_echo_[protocol::kSecOverhead + 7] = {};
    uint8_t relay_echo_len_ = 0;
    uint32_t relay_echo_queued_ms_ = 0;
    uint32_t relay_echo_reference_ms_ = 0;
    bool root_echo_in_flight_ = false;
    struct {
        uint8_t frame[protocol::kOverhead + protocol::kMaxPayload] = {};
        uint8_t len = 0, tries = 0;
        bool in_flight = false;
        uint32_t retry_at = 0;
    } relay_register_;
    bool relayRegisterWaiting() const { return relay_register_.len && !relay_register_.in_flight; }
    Status sendRelayRegister(const RxFrame& received, const uint8_t* frame, size_t len);
    TxSlot   txq_[kTxQueue];
    size_t   txq_head_           = 0;
    size_t   txq_count_          = 0;
    bool     tx_in_flight_       = false;
    bool     tx_uncertain_       = false;
    enum class RxRearm { Idle, Stop, AwaitStop, Listen, AwaitListen, Failed };
    RxRearm rx_rearm_ = RxRearm::Idle;
    uint32_t rx_rearm_sent_ms_ = 0;
    bool advanceRxRearm();
    bool handleRxRearmReply(const char* line);
    void failRxRearm(const char* reason);
    bool     firmware_only_      = false;
    bool firmwareFrameAllowed(const uint8_t* frame,size_t length) const;
    uint32_t in_flight_at_ms_    = 0;  // millis() de la escritura en vuelo
    uint32_t in_flight_guard_ms_ = 0;  // margen antes de darla por perdida
    uint32_t tx_dropped_         = 0;  // encoladas descartadas (cola llena)
    uint32_t tx_timeouts_        = 0;  // en vuelo sin DONE dentro del margen
    TelemetryTxCallback telemetry_tx_callback_ = nullptr;
    RegisterTxCallback register_tx_callback_ = nullptr;
    uint8_t register_tx_fragment_ = UINT8_MAX;
    bool slowChildRegister(const uint8_t* frame, size_t length) const {
        return length >= protocol::kHeaderBytes && frame[protocol::kOffFrameType] == protocol::kFrameNodeRegister &&
               frame[protocol::kOffOriginId] == node_id_ && frame[protocol::kOffHopDst] != protocol::kAddrGateway &&
               slowRegisterAirtime();
    }
    DirectRegisterWindow direct_register_window_;
    bool localRoutine(const uint8_t* frame, size_t len) const {
        using namespace protocol;
        if (len < kHeaderBytes || frame[kOffOriginId] != node_id_ || frame[kOffHopSrc] != node_id_ ||
            frame[kOffDestId] != kAddrGateway || frame[kOffHopDst] != kAddrGateway) return false;
        switch (frame[kOffFrameType]) {
            case kFrameTelemetryRoute: case kFrameHeartbeat: case kFrameModbusDebug:
                return true;
            default: return false;
        }
    }
    bool echoExpired(uint32_t now, uint32_t admitted, size_t len) const {
        return now - admitted > direct_register_window_.echoLifetime(airtimeMs(len), slowRegisterAirtime());
    }
    bool routineOverlapsBeacon(const uint8_t* frame, size_t len, uint32_t now) const {
        if (!root_beacon_relay_ || firmware_only_ || !direct_register_window_.heardRoot() ||
            !localRoutine(frame, len) || !slowRegisterAirtime()) return false;
        const uint32_t reply = frame[protocol::kOffFrameType] == protocol::kFrameTelemetryRoute
            ? gatewayAckWait(len, 1) : 0;
        const size_t beacon = 7 + (sec_enabled_ ? protocol::kSecOverhead : protocol::kOverhead);
        const size_t ack = (sec_enabled_ ? protocol::kSecOverhead : protocol::kOverhead) + kAckPayloadBytes;
        return direct_register_window_.receiveOpportunity(now, airtimeMs(len) + reply, airtimeMs(beacon), airtimeMs(ack));
    }
    size_t firstProtocolFrame() const {
        for (size_t i = 0; i < txq_count_; ++i) {
            const auto& slot = txq_[(txq_head_ + i) % kTxQueue];
            if (!localRoutine(slot.buf, slot.len)) return i;
        }
        return txq_count_;
    }
    void moveToQueueHead(size_t offset) {
        if (!offset) return;
        const TxSlot chosen = txq_[(txq_head_ + offset) % kTxQueue];
        for (size_t i = offset; i; --i)
            txq_[(txq_head_ + i) % kTxQueue] = txq_[(txq_head_ + i - 1) % kTxQueue];
        txq_[txq_head_] = chosen;
    }
    bool directRegisterFits(size_t wire_bytes, bool wait_for_root = false) const {
        const size_t beacon_bytes = (sec_enabled_ ? protocol::kSecOverhead : protocol::kOverhead) + 7;
        return direct_register_window_.permits(millis(), airtimeMs(wire_bytes), airtimeMs(beacon_bytes), wait_for_root);
    }
    uint32_t ack_guard_ms_ = 0;
    void notifyTxResult(const uint8_t* frame, size_t len, uint32_t sample_ts, bool sent);

    // Emite la trama ya, marcándola en vuelo y fijando su margen.
    void startTx(const uint8_t* frame, size_t len, uint32_t sample_ts, uint8_t gateway_hops);

    // Encola la trama. false si la cola está llena o la trama no cabe.
    bool enqueueTx(const uint8_t* frame, size_t len, uint32_t sample_ts = 0);

    void releaseInFlight() {
        if (relay_register_.in_flight) {
            relay_register_.in_flight = false;
            relay_register_.len = 0;
        }
        tx_in_flight_ = false;
        root_echo_in_flight_ = false;
        busy_retry_pending_ = false;
        busy_at_ms_ = 0;
    }
    // Da por resuelta la escritura en vuelo y arranca la siguiente.
    void clearInFlight();

    // Saca de la cola la siguiente trama, si no hay nada en vuelo ni
    // retención activa.
    void startNextQueued();

    bool radioIdleForModbus(uint32_t now) const {
        return rx_rearm_ == RxRearm::Idle && !tx_in_flight_ && now - last_rx_ms_ >= 250;
    }

    // true mientras la ventana de guarda del ACK sigue abierta.
    bool queueHeld() const;

    uint32_t hold_until_ms_ = 0;   // 0 = sin retención

    // Parámetros de radio para el cálculo de ToA (fijados en begin()).
    uint8_t  sf_       = 7;
    uint16_t bw_khz_   = 125;
    uint8_t  cr_index_ = 0;
    uint32_t tx_air_ms_ = 0;     // aire acumulado desde el boot (ms)

    // Time-on-Air en ms (redondeado hacia arriba) de una trama de
    // len_bytes con los parámetros de radio actuales.
    uint32_t airtimeMs(size_t len_bytes) const;

    // Línea en construcción de la UART (eventos asíncronos del RAK3172).
    static constexpr size_t kLineMax = 600;
    char   line_[kLineMax];
    bool   line_discard_ = false;
    size_t line_len_ = 0;

    // Ring buffer de tramas recibidas pendientes de leer por el llamante.
    // Dimensionado para ráfagas de beacon + ACK + relay simultáneos.
    static constexpr size_t kRxRing = 8;
    RxFrame ring_[kRxRing];

    static constexpr size_t kReplacementRxRing = 2;
    RxFrame replacement_rx_[kReplacementRxRing];
    RxFrame replacement_beacon_{};
    bool replacement_beacon_pending_ = false;
    size_t replacement_head_ = 0;
    size_t replacement_count_ = 0;
    uint8_t replacement_gateway_uid_[6] = {};
    uint8_t replacement_parent_ = 0;
    uint8_t replacement_parent_uid_[6] = {};
    uint32_t replacement_parent_boot_ = 0;
    bool replacement_candidate_ = false;
    bool replacementConfigured() const;
    bool replacementPeer(uint8_t address, const uint8_t* uid, uint32_t boot) const;
    bool replacementBeacon(const RxFrame& frame) const;
    bool replacementFrameForUs(const RxFrame& frame) const;
    const char* receiveReplacementFrame(const uint8_t* header, const uint8_t* payload, uint32_t sec_ts,
                                        int16_t rssi, int8_t snr);
    static constexpr size_t kGatewayRecoveryRxRing = 3;
    RxFrame gateway_recovery_rx_[kGatewayRecoveryRxRing];
    size_t gateway_recovery_head_ = 0;
    size_t gateway_recovery_count_ = 0;
    struct RecoveryChild {
        uint32_t boot = 0;
        gateway_recovery_radio::Uid uid{};
        uint8_t hop = 0;
    };
    struct GatewayRecoveryRoute {
        gateway_recovery_radio::Invitation invitation{};
        uint32_t expires_ms = 0;
        uint32_t root_boot = 0;
        uint32_t upstream_boot = 0;
        gateway_recovery_radio::Uid upstream_uid{};
        uint8_t upstream = 0;
        uint16_t forwarded_seq = 0;
        bool forwarded = false;
        bool own_challenge_sent = false;
        uint32_t operational_root_boot = 0;
        uint32_t operational_tx_boot = 0;
        uint32_t operational_counter = 0;
        uint32_t operational_issued_at = 0;
        gateway_recovery_radio::Uid operational_tx_uid{};
        uint16_t operational_approved_seq = 0;
        uint16_t operational_seq = 0;
        bool operational_forwarded = false;

        bool active(uint32_t now) const {
            return upstream != 0 && static_cast<int32_t>(expires_ms - now) > 0;
        }
    } gateway_recovery_route_;
    std::array<RecoveryChild, 254> gateway_recovery_children_{};
    struct GatewayRecoveryKeyScope {
        gateway_recovery_radio::Operation operation{};
        uint32_t generation = 0;
        uint32_t expires_ms = 0;

        bool active(uint32_t now) const {
            return generation && static_cast<int32_t>(expires_ms - now) > 0;
        }
    } gateway_recovery_key_scope_;
    mbedtls_ccm_context gateway_recovery_ccm_{};
    bool gateway_recovery_ccm_ready_ = false;
    bool setGatewayRecoveryKey(const uint8_t* key, const GatewayRecoveryKeyScope& scope);
    mbedtls_ccm_context* gatewayRecoveryCipher();
    bool gatewayRecoveryInvitationFromUpstream(const RxFrame& frame, const gateway_recovery_radio::Invitation& invitation) const;
    void bindGatewayRecoveryRoute(const RxFrame& frame, const gateway_recovery_radio::Invitation& invitation, uint32_t expires_ms);
    bool gatewayRecoveryFrameForUs(const RxFrame& frame) const;
    const char* receiveGatewayRecoveryFrame(const uint8_t* header, const uint8_t* payload, uint32_t sec_ts,
                                           int16_t rssi, int8_t snr, bool operational);
    void fillRxFrame(RxFrame& frame, const uint8_t* header, const uint8_t* payload, uint32_t sec_ts,
                     int16_t rssi, int8_t snr);
    size_t  ring_head_ = 0;  // próxima a leer
    size_t  ring_count_ = 0;

    uint32_t rx_valid_     = 0;
    uint32_t rx_discarded_ = 0;
    uint32_t tx_errors_    = 0;
    uint32_t rx_mic_fail_  = 0;   // sobres con MIC inválido (v2.2)
    uint32_t rx_stale_     = 0;   // control fuera de la ventana de frescura (v2.2)
    uint32_t rx_resync_    = 0;   // veces que se levantó el veto a un beacon rancio

    // Beacons rancios SEGUIDOS, sin ninguna trama admitida por medio. Al
    // llegar a protocol::kStaleBeaconResync se deja pasar el siguiente para
    // que ponga el reloj en hora (§14.5, razonamiento en protocol.h).
    uint8_t  stale_beacons_ = 0;

    // ----- Seguridad v2.2 (frame-format.md §14) -----
    bool                sec_enabled_ = false;
    uint8_t             sec_key_[protocol::kKeyBytes] = {0};
    mbedtls_ccm_context ccm_;
    bool                ccm_ready_ = false;

    // Salt de sesión para sec_ts sin hora (spec §14.4): aleatorio en
    // [1, kSecSaltMax), generado perezosamente y regenerado si el seq
    // propio envuelve sin haber sincronizado nunca.
    uint32_t sec_salt_       = 0;
    uint16_t sec_last_seq_   = 0;   // último seq propio visto sin hora
    bool     sec_seq_seen_   = false;

    // sec_ts para tramas PROPIAS: epoch si hay hora, salt si no (§14.4).
    uint32_t ownSecTs(uint16_t seq);

    // Nonce CCM de 13 B a partir de la cabecera ya serializada + sec_ts
    // (spec §14.3: network, origin, dest, type, seq, sec_ts, hop_src).
    static void buildNonce(uint8_t nonce[protocol::kNonceBytes],
                           const uint8_t* hdr, uint32_t sec_ts);

    // AAD de 15 B: cabecera con los campos mutables por salto a cero
    // (hop_src, hop_dst, ttl) + sec_ts (spec §14.3).
    static void buildAad(uint8_t aad[protocol::kHeaderBytes + protocol::kSecTsBytes],
                         const uint8_t* hdr, uint32_t sec_ts);

    // Serializa cabecera + payload + CRC y emite. Con security ON inserta
    // el sobre (sec_ts + MIC) y cifra el payload (spec §14.2); sec_ts es
    // el del sobre: el de esta transmisión en tramas propias (versión de
    // 8 args, que lo calcula con ownSecTs) o el ORIGINAL en relay y eco
    // de beacon (versión de 9 args).
    Status buildAndSend(uint8_t hop_dst,
                        uint8_t origin_id,
                        uint8_t dest_id,
                        uint16_t seq,
                        uint8_t frame_type,
                        uint8_t ttl,
                        const uint8_t* payload,
                        uint8_t payload_length);
    Status buildAndSend(uint8_t hop_dst,
                        uint8_t origin_id,
                        uint8_t dest_id,
                        uint16_t seq,
                        uint8_t frame_type,
                        uint8_t ttl,
                        const uint8_t* payload,
                        uint8_t payload_length,
                        uint32_t sec_ts, const RxFrame* identity = nullptr,
                        const deviceid::Stamp* echo_origin = nullptr, bool replacement_transport = false,
                        bool gateway_recovery_transport = false, bool gateway_recovery_operational = false);

    // Emite AT+PSEND=<hex> sin bloquear (no espera el OK del módulo).
    // sendRaw guarda la trama para el reintento rápido de CAD; writePsend
    // solo escribe el comando (lo usan sendRaw y el reintento en poll()).
    Status sendRaw(const uint8_t* frame, size_t len, uint32_t sample_ts = 0);
    void   writePsend(const uint8_t* frame, size_t len);

    // Pregunta AT+VER=? y guarda la respuesta en fw_version_ (bloqueante,
    // ventana corta; solo se usa una vez en begin(), antes del loop).
    void queryVersion();

    // Procesa una línea completa; si es un evento RXP2P, decodifica y valida.
    void handleLine(const char* line);

    // Valida la trama binaria según frame-format.md §10 y la encola.
    const char* handleRawFrame(const uint8_t* buf, size_t len, int16_t rssi, int8_t snr);

    // CRC-16 Modbus (polinomio 0xA001, valor inicial 0xFFFF).
    static uint16_t crc16(const uint8_t* data, size_t len);
};
