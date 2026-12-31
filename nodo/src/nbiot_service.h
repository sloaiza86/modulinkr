// ModuLinkr, servicio NB-IoT no bloqueante
//
// Envuelve al driver Nbiot en una tarea FreeRTOS fijada al núcleo 0 del
// ESP32 (el loop de Arduino corre en el núcleo 1). Todos los comandos AT,
// con sus esperas de segundos, ocurren dentro de la tarea: el mesh LoRa
// nunca se detiene por el módem.
//
// Máquina de estados de la tarea:
//
//   UART, SIM, APN, REGISTRO (poll CEREG cada 5 s),
//   MQTT_START, MQTT_CONNECT, LISTO.
//
// En LISTO la tarea atiende una cola de publicaciones (batches JSON) y
// consulta el registro celular y la sesión MQTT cada 60 s por UART y
// refresca CSQ periódicamente.
// Una sesión desconectada se reinicia; los fallos de inicialización o
// publicación reinician el servicio tras un backoff de 30 s.
//
// v2.1 (10-jul-2026): el estado CLOCK_SYNC (hora de red NITZ vía CCLK)
// desaparece; la fuente de hora del sistema es el gateway (nodeclock,
// frame-format.md §13.4). Este servicio solo interviene como ÚLTIMO
// recurso: requestNtpSync() encola un intento de NTP sobre la sesión de
// datos, que el loop pide únicamente cuando va a publicar un batch sin
// reloj sincronizado (batch-format.md §6).
//
// El loop principal consulta el estado con getters lockless (campos de
// 32 bits alineados, lectura atómica en ESP32) y publica con publish(),
// que solo encola (no bloquea).

#pragma once

#include <Arduino.h>
#include <mutex>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/queue.h>

#include "nbiot.h"
#include "mqtt_identity_transport.h"
#include "mqtt_identity.h"
#include "operator_recovery.h"

class NbiotService {
public:
    struct Config {
        HardwareSerial* uart;
        int8_t          rx_pin;
        int8_t          tx_pin;
        uint32_t        baudrate;
        const char*     apn;
        const char*     user;
        const char*     pass;
        const char*     broker;
        uint16_t        port;
        bool            tls;
        const char*     client_id;
        const char*     topic_commands = nullptr;
        const char*     topic_batch;  // topic donde se publican los batches
    };

    enum class State : uint8_t {
        IDLE = 0,
        UART_INIT,
        SIM_CHECK,
        APN_CONFIG,
        REGISTERING,
        MQTT_START,
        MQTT_CONNECT,
        READY,
        BACKOFF,
    };

    // Lanza la tarea en el núcleo 0. No bloquea.
    bool begin(const Config& cfg);

    // True cuando la sesión MQTT está operativa (puede aceptar batches).
    bool ready() const {
        return state_ == State::READY && mqttStatus() == Nbiot::MqttState::CONNECTED;
    }

    Nbiot::MqttState mqttStatus() const {
        const auto registration = registrationStatus();
        if (registration == Nbiot::CeregStatus::UNKNOWN) return Nbiot::MqttState::UNKNOWN;
        if (!isRegistered(registration)) return Nbiot::MqttState::DISCONNECTED;
        const auto status = mqtt_state_;
        // Una tarea detenida no debe anunciar una comprobación vieja como actual.
        if (status == Nbiot::MqttState::CONNECTED
            && uint32_t(millis() - last_mqtt_check_ms_) > kMqttStatusMaxAgeMs) {
            return Nbiot::MqttState::UNKNOWN;
        }
        return status;
    }

    Nbiot::CeregStatus registrationStatus() const {
        if (uint32_t(millis() - last_registration_check_ms_) > kMqttStatusMaxAgeMs) {
            return Nbiot::CeregStatus::UNKNOWN;
        }
        return registration_state_;
    }

    State state() const { return state_; }
    static const char* stateName(State s);

    // Estado compacto para el heartbeat del supernodo (frame-format.md §6):
    // bit 0 = registrado en la red celular (pasó REGISTERING), bit 1 =
    // conectado al broker MQTT cloud, bit 2 = estado MQTT desconocido,
    // bit 3 = registro celular desconocido. El registro no se deduce de READY.
    uint8_t statusFlags() const {
        uint8_t f = 0;
        const auto registration = registrationStatus();
        if (isRegistered(registration)) f |= 0x01;
        if (registration == Nbiot::CeregStatus::UNKNOWN) f |= 0x08;
        const auto mqtt = mqttStatus();
        if (state_ == State::READY && mqtt == Nbiot::MqttState::CONNECTED) f |= 0x02;
        if (mqtt == Nbiot::MqttState::UNKNOWN) f |= 0x04;
        return f;
    }

    // Calidad de señal en dBm (INT8_MIN si desconocida). Cacheada por la
    // tarea; asoma al SN_OFFER como byte CSQ crudo vía csqRaw().
    int8_t  csqDbm() const { return csq_dbm_; }
    uint8_t csqRaw() const;  // 0-31, 0xFF si desconocida (spec §8.2)

    // Encola un intento de NTP sobre NB-IoT. Desde v3.0 es la fuente
    // ACTIVA de hora del supernodo (frame-format.md §13.4): ntpTick de
    // main.cpp lo llama desde que el módem está listo mientras el reloj
    // siga sin sincronizar. Se ignora si ya hay uno pendiente o si el
    // último intento fue hace menos de kNtpCooldownMs (para no
    // martillear un módem que no soporta el comando). El resultado, si
    // lo hay, entra al reloj del sistema vía nodeclock::sync().
    void requestNtpSync();

    // Un lote en vuelo conserva el digest de los mismos bytes enviados al módem.
    bool publish(const char* json, uint32_t batch_id, uint16_t expected_mask);
    uint16_t storedBatchMask(uint32_t batch_id);
    bool batchPublishFinished(uint32_t batch_id);

    bool receiveCommand(char* out, size_t capacity);
    enum class MessageState : uint8_t { PENDING, PUBLISHED, FAILED };
    bool publishMessage(const char* topic, const char* json, uint32_t* ticket = nullptr, uint32_t ttl_ms = 0);
    MessageState messageState(uint32_t ticket);
    uint32_t lastMessagePublished() const { return last_message_published_; }

    uint32_t lastPublishedBatchId() const { return last_published_batch_id_; }

    uint32_t publishedOk() const { return published_ok_; }
    uint32_t publishedErr() const { return published_err_; }

private:
    static constexpr size_t   kQueueDepth       = 4;
    static constexpr uint32_t kBackoffMs        = 30000;
    static constexpr uint32_t kRegisterPollMs   = 5000;
    static constexpr uint32_t kCsqRefreshMs     = 30000;
    static constexpr uint32_t kMqttCheckMs      = 60000;
    static constexpr uint32_t kMqttStatusMaxAgeMs = 180000;
    static constexpr uint32_t kRepeatedStatusLogMs = 120000;
    static constexpr uint32_t kRegisterLimitMs  = 30UL * 60UL * 1000UL;
    static constexpr uint32_t kNtpCooldownMs    = 5UL * 60UL * 1000UL;
    static constexpr uint32_t kCandidateRetryMs = 10UL * 60UL * 1000UL;

    // Elemento de la cola: puntero al JSON (strdup) y su batch_id.
    struct PubItem {
        char*    json;
        uint32_t batch_id;
        char topic[80]={};
        uint32_t ticket=0;
        uint32_t queued_at_ms=0;
        uint32_t ttl_ms=0;
    };

    enum class BatchState : uint8_t { QUEUED, SENDING, FINISHED };
    bool startBatchPublish(uint32_t batch_id);
    void setBatchState(uint32_t batch_id, BatchState state);
    void receiveBatchReceipt(const char* json);
    bool startMqtt(bool recovery_check);
    bool retryPublicTrust();
    bool subscribeApplicationTopics();
    bool deferMqttCandidate(const char* phase);
    static void messageReceived(const char* topic, const char* json, void* context);
    static void taskEntry(void* arg);
    static bool isRegistered(Nbiot::CeregStatus status) {
        return status == Nbiot::CeregStatus::REGISTERED_HOME
            || status == Nbiot::CeregStatus::REGISTERED_ROAMING;
    }
    Nbiot::CeregStatus refreshRegistration();
    void beginRegistration(bool searching);
    void run();
    bool step();  // ejecuta un paso de la máquina; false si debe ir a backoff

    char identity_batch_topic_[96] = {}, identity_command_topic_[96] = {};
    char receipt_topic_[64] = {};
    std::mutex batch_mutex_;
    uint32_t receipt_batch_id_ = 0;
    char receipt_digest_[65] = {};
    uint16_t expected_mask_ = 0;
    uint16_t stored_mask_ = 0;
    BatchState batch_state_ = BatchState::FINISHED;
    bool batch_started_ = false;
    // El callback del módem solo marca el recibo. La tarea consulta el operador al salir del parser.
    bool delivery_receipt_pending_ = false;
    uint32_t tracked_message_ticket_ = 0;
    MessageState tracked_message_state_ = MessageState::FAILED;

    Config  cfg_{};
    Nbiot   modem_;
    OperatorRecovery operator_recovery_;
    MqttIdentityTransport identity_transport_;
    mqttidentity::Attempt mqtt_attempt_;
    uint32_t candidate_deferred_ms_ = 0;
    bool candidate_deferred_ = false, candidate_initial_ = false;
    enum class PublicTlsAttempt { NORMAL, PROBE, NEXT };
    PublicTlsAttempt public_tls_attempt_ = PublicTlsAttempt::NORMAL;
    mqttidentity::PublicTrust public_trust_;
    bool public_try_next_ = false, public_fallback_old_ = false;
    bool public_plan_current_ = false, public_candidate_valid_ = false, public_deferred_ = false;
    uint32_t public_retry_ms_ = 0;
    uint32_t public_cleanup_attempt_ms_ = 0;
    std::string mqtt_root_, mqtt_fingerprint_;

    TaskHandle_t  task_   = nullptr;
    QueueHandle_t queue_  = nullptr;
    QueueHandle_t telemetry_queue_ = nullptr;

    QueueHandle_t commands_ = nullptr;

    volatile State    state_        = State::IDLE;
    volatile Nbiot::MqttState mqtt_state_ = Nbiot::MqttState::UNKNOWN;
    volatile uint32_t last_mqtt_check_ms_ = 0;
    volatile Nbiot::CeregStatus registration_state_ = Nbiot::CeregStatus::UNKNOWN;
    volatile uint32_t last_registration_check_ms_ = 0;
    bool registration_reported_ = false, mqtt_reported_ = false;
    Nbiot::CeregStatus reported_registration_ = Nbiot::CeregStatus::UNKNOWN;
    Nbiot::MqttState reported_mqtt_ = Nbiot::MqttState::UNKNOWN;
    uint32_t last_registration_report_ms_ = 0, last_mqtt_report_ms_ = 0;
    volatile int8_t   csq_dbm_      = INT8_MIN;
    volatile uint32_t published_ok_  = 0;
    volatile uint32_t published_err_ = 0;
    volatile uint32_t last_published_batch_id_ = 0;  // Publicación confirmada por el módem.

    // Intento NTP encolado (último recurso de hora). ntp_pending_ queda
    // true desde requestNtpSync() hasta que el intento termina, con éxito
    // o sin él; ntp_last_try_ms_ gobierna el cooldown.
    volatile bool     ntp_pending_     = false;
    volatile uint32_t ntp_last_try_ms_ = 0;

    uint32_t next_message_ticket_ = 0;
    volatile uint32_t last_message_published_ = 0;
    uint32_t register_start_ms_ = 0;
    bool search_window_active_ = false;
    uint32_t last_csq_ms_       = 0;
};
