// ModuLinkr, driver NB-IoT sobre M5Stack NB-IoT 2 Unit (SIMCom SIM7028)
//
// Fase 1 (H3 diagnóstico). Comunicación por HardwareSerial a 115200 baud
// sobre los pines del Grove HY2.0 del Atom Lite (GPIO 32 RX, GPIO 26 TX).
// El SIM7028 no soporta SoftwareSerial fiable a 115200, así que se
// reasigna un HardwareSerial libre (Serial2 en este modo, donde LoRa no
// se inicializa).

#pragma once
#include "mqtt_receive.h"

#include <Arduino.h>
#include <string>

class Nbiot {
public:
    // Capacidad declarada por el SIM7028 del banco mediante CMQTTPAYLOAD=?.
    static constexpr size_t kMaxPublishPayloadBytes = 1024;
    enum class CeregStatus : uint8_t {
        NOT_REGISTERED       = 0,
        REGISTERED_HOME      = 1,
        SEARCHING            = 2,
        REGISTRATION_DENIED  = 3,
        UNKNOWN              = 4,
        REGISTERED_ROAMING   = 5,
    };

    bool begin(HardwareSerial& uart,
               int8_t rx_pin = 32,
               int8_t tx_pin = 26,
               uint32_t baudrate = 115200);

    // Si verbose es true, cada comando AT enviado y su respuesta se
    // registran como at.command y at.response en el diagnóstico.
    // Permite comprobar la SIM y la red sin mostrar credenciales MQTT.
    void setVerbose(bool v) { verbose_ = v; }

    bool ensureFullFunctionality();
    bool isSimReady();
    String readIMSI();
    String readIMEI();
    struct OperatorStatus {
        int8_t mode = -1;
        char plmn[7]{};
    };
    enum class SelectionResult { OK, ERROR, UNCERTAIN };
    bool operatorStatus(OperatorStatus& status);
    bool servingPlmn(char out[7]);
    bool simFingerprint(uint8_t out[16]);
    SelectionResult selectOperator(const char* plmn);
    void setOperationWindow(uint32_t duration_ms) {
        operation_start_ms_ = millis();
        operation_duration_ms_ = duration_ms;
    }

    uint32_t operationTimeLeft(uint32_t limit_ms) const {
        if (!operation_duration_ms_) return limit_ms;
        const uint32_t elapsed_ms = millis() - operation_start_ms_;
        if (elapsed_ms >= operation_duration_ms_) return 0;
        const uint32_t remaining_ms = operation_duration_ms_ - elapsed_ms;
        return remaining_ms < limit_ms ? remaining_ms : limit_ms;
    }
    String readCOPS();  // operador registrado (vacío si aún no está)

    // Configuración de radio: bandas activas y modo de red (NB-IoT vs LTE-M).
    String readCBAND();
    String readCMNB();

    // Scan completo de operadores visibles. Bloqueante 60-120 s.
    // Devuelve el bloque +COPS: del módulo, o cadena vacía si timeout.
    String scanOPS(uint32_t timeout_ms = 120000);

    // ============================================================
    // MQTT (usa la pila integrada del SIM7028 vía comandos AT+CMQTT*)
    // ============================================================

    // Limpia cualquier sesión MQTT residual del SIM7028. Llamar antes
    // de mqttBegin en el setup, especialmente si el módulo no ha
    // perdido alimentación entre boots del Atom (el SIM7028 tiene
    // estado MQTT propio que sobrevive a reinicios del MCU). Los
    // comandos individuales fallan silenciosamente si nada estaba
    // activo, lo cual es el comportamiento deseado.
    bool mqttReset();

    // TLS exige identidad instalada, validación del servidor y RTC vigente.
    enum class IdentityFiles : uint8_t { ACTIVE, RENEWAL, INITIAL, REPLACEMENT_PROBE };
    bool loadClientIdentity(const char* certificate, const char* key, const char* ca, const char* uid,
                            unsigned slot, bool uploaded, IdentityFiles files);
    bool loadPublicServerAuthority(const char* ca);
    bool removeRetiredPublicAuthority(const std::string& filename, bool mqtt_stopped);
    bool setClock(uint32_t epoch);
    bool mqttBegin(const char* client_id, bool tls = false, uint8_t ssl_ctx = 0);

    // Conecta a un broker MQTT. La dirección interna es "tcp://broker:port"
    // (el TLS se activa por el contexto SSL enlazado en mqttBegin, no por
    // el esquema de la URL). Si user no es nullptr ni vacío, añade las
    // credenciales de autenticación MQTT (username/password).
    bool mqttConnect(const char* broker,
                     uint16_t    port,
                     uint16_t    keepalive_s = 600,
                     bool        clean_session = true,
                     const char* user = nullptr,
                     const char* pass = nullptr);

    enum class MqttState : uint8_t { UNKNOWN, DISCONNECTED, CONNECTED };

    // Consulta local por UART. Una respuesta incompleta no prueba desconexión.
    MqttState mqttConnectionState();

    // Publica payload (texto). Implementación de 3 pasos:
    //   AT+CMQTTTOPIC → topic → AT+CMQTTPAYLOAD → payload → AT+CMQTTPUB
    // qos: 0 (at most once), 1 (at least once), 2 (exactly once).
    bool mqttPublish(const char* topic, const char* payload, uint8_t qos = 0);

    // Cierra la sesión y libera el cliente.
    bool mqttDisconnect();
    bool mqttSubscribe(const char* topic);
    void setMessageCallback(MqttReceive::Callback callback, void* context) {
        receive_.callback=callback; receive_.context=context;
    }
    void pollMessages();

    // Comprueba el contexto 1 antes de aplicar cambios al perfil del operador.
    bool configureAPN(const char* apn, const char* user, const char* pass);

    int8_t getCSQ();
    CeregStatus getCEREG();
    static const char* ceregToString(CeregStatus s);

    // Lectura del RTC del módulo (AT+CCLK?). Devuelve epoch Unix UTC en
    // segundos, o 0 si el módulo no tiene hora válida (sin sincronizar
    // reporta el año 80, la época GSM). El SIM7028 entrega la hora local
    // con desfase en cuartos de hora; aquí se convierte a UTC.
    //
    // Nota v2.1 (10-jul-2026): la hora de red NITZ nunca llegó a poblar
    // este RTC en banco, así que readClock() dejó de ser fuente de hora
    // por sí misma. Se conserva como paso final de ntpSync(): el NTP del
    // módulo fija el RTC y esta lectura lo recoge.
    uint32_t readClock();

    // NTP sobre la sesión de datos NB-IoT (batch-format.md §6, último
    // recurso cuando no hay hora del gateway). Devuelve epoch Unix UTC o
    // 0 si falló. Bloqueante; llamar solo desde la tarea
    // del servicio NB-IoT, nunca desde el loop.
    //
    // Usa AT+CNTP con zona UTC y exige +CNTP: 0 (SIM7028 §8.2.1)
    // antes de consultar el RTC. Sin esa confirmación devuelve 0 y
    // ntpTick conserva el reintento sin dar la hora por sincronizada.
    uint32_t ntpSync(const char* server = "pool.ntp.org");

    bool sendAT(const char* cmd,
                const char* expected = "OK",
                uint32_t timeout_ms = 3000);
    String readResponse(uint32_t timeout_ms = 3000,
                        const char* terminator = "OK");

    // Última respuesta cruda recibida del módulo. Útil para mostrar el
    // error cuando un comando falla.
    String lastResponse() const { return last_response_; }

    Stream* stream() { return uart_; }

private:
    MqttReceive receive_;
    bool setupCommand(const char* command, const char* prefix, String& value,
                      uint32_t timeout_ms = 3000, bool context = false, bool multiline = false);
    bool restoreFullFunctionality();
    int readByte();
    bool readCertificateResult(uint32_t timeout_ms);
    bool waitPrompt(char target, uint32_t timeout, String& response);
    bool downloadCertificate(const char* filename, const char* content);
    char client_certificate_[32] = {}, client_key_[32] = {}, server_ca_[32] = {};
    bool sslConfigure(uint8_t ctx);

    uint32_t operation_start_ms_ = 0;
    uint32_t operation_duration_ms_ = 0;
    HardwareSerial* uart_ = nullptr;
    bool            verbose_ = false;
    String          last_response_;
};
