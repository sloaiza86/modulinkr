#include "../../shared/diagnostic_log.h"
// ModuLinkr, driver NB-IoT (implementación, fase 1 diagnóstico)

#include "nbiot.h"
#include "nbiot_error.h"

#include <Arduino.h>
#include <ctime>
#include "mqtt_public_ca_file.h"

namespace {

constexpr uint32_t kReadChunkDelayMs = 5;

String trim(const String& s) {
    String r = s;
    r.trim();
    return r;
}

// Devuelve la primera subcadena de 14 a 17 dígitos consecutivos hallada
// en `r`, o cadena vacía si no encuentra ninguna. Útil para parsear
// IMEI o IMSI sin importar si el módulo prefija con "+CGSN: " o no.
String firstDigitsBlock(const String& r) {
    int i = 0;
    while (i < (int)r.length()) {
        if (isDigit(r[i])) {
            int j = i;
            while (j < (int)r.length() && isDigit(r[j])) ++j;
            const int len = j - i;
            if (len >= 14 && len <= 17) {
                return r.substring(i, j);
            }
            i = j;
        } else {
            ++i;
        }
    }
    return String();
}

}  // namespace

bool Nbiot::begin(HardwareSerial& uart,
                  int8_t rx_pin,
                  int8_t tx_pin,
                  uint32_t baudrate) {
    uart_   = &uart;

    // Un comando MQTT completo supera los 256 bytes de la UART por defecto.
    // Se configura antes de begin, también al recuperar una sesión fallida.
    uart_->end();
    receive_.reset();
    const size_t rx_buffer = uart_->setRxBufferSize(2048);
    if (rx_buffer < 2048) {
        diag::log("ERROR", "node.nbiot", "nbiot.uart_buffer_failed",
                  "requested_bytes=2048 actual_bytes=%u", static_cast<unsigned>(rx_buffer));
        return false;
    }
    uart_->begin(baudrate, SERIAL_8N1, rx_pin, tx_pin);
    diag::log("INFO", "node.nbiot", "nbiot.uart_ready",
              "rx_buffer_bytes=%u baud=%lu", static_cast<unsigned>(rx_buffer), static_cast<unsigned long>(baudrate));

    delay(800);
    pollMessages();

    sendAT("ATE0", "OK", 1000);
    sendAT("AT+CMEE=2", "OK", 1000);

    for (uint8_t attempt = 0; attempt < 8; ++attempt) {
        if (sendAT("AT", "OK", 1500)) {
            return true;
        }
        delay(1000);
    }
    return false;
}

bool Nbiot::isSimReady() {
    String state;
    if (!setupCommand("AT+CPIN?", "+CPIN:", state)) return false;
    last_response_ = state.length() ? state : "missing_sim_state";
    return state == "READY";
}

String Nbiot::readIMSI() {
    if (uart_ == nullptr) return String();
    pollMessages();
    uart_->println("AT+CIMI");
    const String r = readResponse(3000, "OK");
    last_response_ = r;
    return firstDigitsBlock(r);
}

String Nbiot::readIMEI() {
    if (uart_ == nullptr) return String();
    pollMessages();
    uart_->println("AT+CGSN");
    const String r = readResponse(3000, "OK");
    last_response_ = r;
    return firstDigitsBlock(r);
}

String Nbiot::readCOPS() {
    if (uart_ == nullptr) return String();
    pollMessages();
    uart_->println("AT+COPS?");
    const String r = readResponse(3000, "OK");
    last_response_ = r;

    // Formato +COPS: <mode>,<format>,"<operator>",<act>
    const int cops_pos = r.indexOf("+COPS:");
    if (cops_pos < 0) return String();
    const int quote1 = r.indexOf('"', cops_pos);
    if (quote1 < 0) return String();
    const int quote2 = r.indexOf('"', quote1 + 1);
    if (quote2 < 0) return String();
    return r.substring(quote1 + 1, quote2);
}

String Nbiot::readCBAND() {
    if (uart_ == nullptr) return String();
    pollMessages();
    uart_->println("AT+CBAND?");
    const String r = readResponse(3000, "OK");
    last_response_ = r;
    String t = r;
    t.trim();
    return t;
}

String Nbiot::readCMNB() {
    if (uart_ == nullptr) return String();
    pollMessages();
    uart_->println("AT+CMNB?");
    const String r = readResponse(3000, "OK");
    last_response_ = r;
    String t = r;
    t.trim();
    return t;
}

String Nbiot::scanOPS(uint32_t timeout_ms) {
    if (uart_ == nullptr) return String();
    pollMessages();
    uart_->println("AT+COPS=?");
    const String r = readResponse(timeout_ms, "OK");
    last_response_ = r;
    String t = r;
    t.trim();
    return t;
}

int Nbiot::readByte() {
    const int c=uart_->read();
    if(c>=0 && receive_.feed(static_cast<char>(c),millis())) return -1;
    return c;
}

void Nbiot::pollMessages() {
    if(!uart_) return;
    while (uart_->available() && operationTimeLeft(1)) readByte();
}
bool Nbiot::waitPrompt(char target,uint32_t timeout,String& response) {
    response=String();
    timeout=operationTimeLeft(timeout);
    const uint32_t start=millis();
    while(millis()-start<timeout) {
        while(uart_->available() && millis()-start<timeout) {
            const int c=readByte();
            if(c>=0) response+=static_cast<char>(c);
            if(c==target) return true;
        }
        const uint32_t elapsed=millis()-start;
        if(elapsed>=timeout) break;
        const uint32_t remaining=timeout-elapsed;
        delay(remaining<kReadChunkDelayMs ? remaining : kReadChunkDelayMs);
    }
    return false;
}
bool Nbiot::mqttSubscribe(const char* topic) {
    if(!uart_ || !topic || !*topic || strlen(topic)>79) return false;
    char cmd[48]; snprintf(cmd,sizeof(cmd),"AT+CMQTTSUB=0,%u,1",unsigned(strlen(topic)));
    pollMessages(); uart_->println(cmd);
    if(!waitPrompt('>',5000,last_response_)) return false;
    uart_->write(reinterpret_cast<const uint8_t*>(topic),strlen(topic));
    const String response=readResponse(30000,"+CMQTTSUB:"); last_response_=response;
    int client=-1,result=-1;
    const int at=response.indexOf("+CMQTTSUB:");
    return at>=0 && sscanf(response.c_str()+at,"+CMQTTSUB: %d,%d",&client,&result)==2 && client==0 && result==0;
}

bool Nbiot::mqttReset() {
    if (uart_ == nullptr) return false;
    const bool stopped = mqttDisconnect();
    delay(operationTimeLeft(200));
    return stopped;
}

bool Nbiot::downloadCertificate(const char* filename, const char* content) {
    if (!uart_ || !filename || !content || !*content || strlen(content) > 10240) return false;
    char command[96];
    snprintf(command, sizeof(command), "AT+CCERTDOWN=\"%s\",%u", filename, static_cast<unsigned>(strlen(content)));
    pollMessages();
    // Reservar el plazo del prompt y la escritura completa antes de anunciar el tamaño.
    if (operationTimeLeft(7000) < 7000) return false;
    uart_->println(command);
    String response;
    if (!waitPrompt('>', 5000, response)) {
        last_response_ = "tls_material_prompt_failed";
        logNbiotError("tls_material", last_response_.c_str());
        return false;
    }
    const size_t written = uart_->write(reinterpret_cast<const uint8_t*>(content), strlen(content));
    const bool accepted = readCertificateResult(10000);
    const bool ok = written == strlen(content) && accepted;
    last_response_ = ok ? "tls_material_loaded" : "tls_material_load_failed";
    if (!ok) logNbiotError("tls_material", last_response_.c_str());
    return ok;
}

bool Nbiot::readCertificateResult(uint32_t timeout_ms) {
    timeout_ms = operationTimeLeft(timeout_ms);
    // El módem puede devolver material TLS incluso después de desactivar el eco.
    char line[16] = {};
    size_t length = 0;
    const uint32_t start = millis();
    while (millis() - start < timeout_ms) {
        while (uart_->available() && millis() - start < timeout_ms) {
            const int current = readByte();
            if (current < 0) continue;
            if (current != '\r' && current != '\n') {
                if (length < sizeof(line) - 1) line[length++] = static_cast<char>(current);
                else length = sizeof(line);
                continue;
            }
            if (length == 2 && memcmp(line, "OK", 2) == 0) return true;
            if ((length == 5 && memcmp(line, "ERROR", 5) == 0)
                    || (length >= 11 && (memcmp(line, "+CME ERROR:", 11) == 0
                                          || memcmp(line, "+CMS ERROR:", 11) == 0))) return false;
            length = 0;
        }
        delay(5);
    }
    return false;
}

bool Nbiot::loadClientIdentity(const char* certificate, const char* key, const char* ca, const char* uid,
                              unsigned slot, bool uploaded, IdentityFiles identity_files) {
    if (!uart_ || !uid || strlen(uid) != 12 || slot > 1 || !sendAT("ATE0", "OK", 1000)) return false;
    for (size_t index = 0; index < 12; ++index) if (!((uid[index] >= '0' && uid[index] <= '9') || (uid[index] >= 'a' && uid[index] <= 'f'))) return false;
    const bool probe = identity_files == IdentityFiles::REPLACEMENT_PROBE;
    if (probe) {
        snprintf(client_certificate_, sizeof(client_certificate_), "ml-probe-client.pem");
        snprintf(server_ca_, sizeof(server_ca_), "ml-probe-ca.pem");
        snprintf(client_key_, sizeof(client_key_), "ml-probe-key.pem");
    } else {
        snprintf(client_certificate_, sizeof(client_certificate_), "ml-client-%u.pem", slot);
        snprintf(server_ca_, sizeof(server_ca_), "ml-server-ca-%u.pem", slot);
        snprintf(client_key_, sizeof(client_key_), "ml-%s.key", uid);
    }
    if (!sendAT("AT+CCERTLIST", "OK", 12000)) return false;
    const String files = last_response_;
    const auto present = [&files](const char* name) { return files.indexOf(String("\"") + name + "\"") >= 0; };
    const auto install = [&](const char* name, const char* content, bool replace) {
        if (present(name)) {
            if (!replace) return true;
            char command[80];
            snprintf(command, sizeof(command), "AT+CCERTDELE=\"%s\"", name);
            if (!sendAT(command, "OK", 12000)) return false;
        }
        return downloadCertificate(name, content);
    };
    // La renovación usa la misma clave. La otra ranura queda disponible para volver a la identidad activa.
    const bool replace_key = probe || (identity_files == IdentityFiles::INITIAL && !uploaded);
    const bool replace_certificates = identity_files != IdentityFiles::ACTIVE && !uploaded;
    return install(client_key_, key, replace_key) &&
           install(client_certificate_, certificate, replace_certificates) &&
           install(server_ca_, ca, replace_certificates);
}

bool Nbiot::loadPublicServerAuthority(const char* ca) {
    const auto name = mqttcredentials::publicCaFile(ca);
    if (name.empty() || !sendAT("AT+CCERTLIST", "OK", 12000)) return false;
    const bool present = last_response_.indexOf(String("\"") + name.c_str() + "\"") >= 0;
    if (!present && !downloadCertificate(name.c_str(), ca)) return false;
    snprintf(server_ca_, sizeof(server_ca_), "%s", name.c_str());
    return true;
}

bool Nbiot::removeRetiredPublicAuthority(const std::string& filename, bool mqtt_stopped) {
    if (!uart_ || !mqttcredentials::isPublicCaFile(filename)) return false;
    if (!mqtt_stopped) {
        // Tras reiniciar, CMQTTSTOP puede devolver ERROR si MQTT ya estaba parado.
        pollMessages();
        uart_->println("AT+CMQTTSTART");
        if (readResponse(12000, "+CMQTTSTART:").indexOf("+CMQTTSTART: 0\r\n") < 0) return false;
        pollMessages();
        uart_->println("AT+CMQTTSTOP");
        if (readResponse(12000, "+CMQTTSTOP:").indexOf("+CMQTTSTOP: 0\r\n") < 0) return false;
    }
    char command[48];
    snprintf(command, sizeof(command), "AT+CCERTDELE=\"%s\"", filename.c_str());
    String ignored;
    if (setupCommand(command, nullptr, ignored, 12000)) return true;
    // Si hubo un reinicio después de borrar, el listado confirma la ausencia.
    pollMessages();
    uart_->println("AT+CCERTLIST");
    const auto list = readResponse(12000, "\r\nOK\r\n");
    return list.indexOf("\r\nOK\r\n") >= 0 &&
        list.indexOf(String("\"") + filename.c_str() + "\"") < 0;
}

bool Nbiot::setClock(uint32_t epoch) {
    if (!uart_ || epoch < 1700000000) return false;
    const time_t seconds = epoch;
    tm value{};
    if (!gmtime_r(&seconds, &value) || value.tm_year < 123 || value.tm_year > 199) return false;
    char command[72];
    snprintf(command, sizeof(command), "AT+CCLK=\"%04d/%02d/%02d,%02d:%02d:%02d+00\"",
        value.tm_year + 1900, value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    return sendAT(command, "OK", 3000);
}

bool Nbiot::sslConfigure(uint8_t ctx) {
    if (!uart_ || !client_certificate_[0] || !client_key_[0] || !server_ca_[0]) return false;
    char cmd[96];
    for (const auto* setting : {"sslversion", "authmode", "ignorelocaltime", "enableSNI"}) {
        const int value = !strcmp(setting, "sslversion") ? 3 : !strcmp(setting, "authmode") ? 2 : !strcmp(setting, "enableSNI") ? 1 : 0;
        snprintf(cmd, sizeof(cmd), "AT+CSSLCFG=\"%s\",%u,%d", setting, ctx, value);
        if (!sendAT(cmd, "OK", 3000)) return false;
    }
    const char* settings[] = {"cacert", "clientcert", "clientkey"};
    const char* values[] = {server_ca_, client_certificate_, client_key_};
    for (size_t index = 0; index < 3; ++index) {
        snprintf(cmd, sizeof(cmd), "AT+CSSLCFG=\"%s\",%u,\"%s\"", settings[index], ctx, values[index]);
        if (!sendAT(cmd, "OK", 3000)) return false;
    }
    return true;
}

bool Nbiot::mqttBegin(const char* client_id, bool tls, uint8_t ssl_ctx) {
    if (uart_ == nullptr) return false;

    // Contexto SSL listo ANTES de arrancar la pila MQTT (v2.3).
    if (!tls || !sslConfigure(ssl_ctx)) {
        diag::log("ERROR", "node.nbiot", "nbiot.tls.config_rejected", "action=reject");
        return false;
    }

    // Arranca el servicio MQTT. Activa el PDP context internamente.
    if (verbose_) diag::log("DEBUG", "node.at", "at.command", "data=AT+CMQTTSTART");
    pollMessages();
    if (operationTimeLeft(15000) < 15000) return false;
    uart_->println("AT+CMQTTSTART");

    // Espera URC +CMQTTSTART: 0. Si ya estaba arrancado responde ERROR,
    // en ese caso seguimos.
    String r = readResponse(15000, "+CMQTTSTART:");
    last_response_ = r;
    if (verbose_) {
        String t = r; t.trim();
        diag::log("DEBUG", "node.at", "at.response", "data=%s\n", t.c_str());
    }
    if (r.indexOf("+CMQTTSTART: 0") < 0 && r.indexOf("ERROR") < 0) {
        return false;
    }

    // Registra el cliente. server_type=1 marca la sesión como SSL/TLS.
    char cmd[100];
    snprintf(cmd, sizeof(cmd), "AT+CMQTTACCQ=0,\"%s\",%u", client_id, tls ? 1 : 0);
    if (!sendAT(cmd, "OK", 5000)) {
        // ERROR puede ser "client_index_in_use", aceptable si ya estaba.
        if (last_response_.indexOf("19") < 0 &&
            last_response_.indexOf("ERROR") >= 0) {
            return false;
        }
    }

    // Enlaza el contexto SSL a la sesión MQTT (session_id 0). Debe ir tras
    // ACCQ y antes de CONNECT.
    if (tls) {
        snprintf(cmd, sizeof(cmd), "AT+CMQTTSSLCFG=0,%u", ssl_ctx);
        if (!sendAT(cmd, "OK", 3000)) {
            diag::log("ERROR", "node.nbiot", "nbiot.mqtt.tls_config_failed", "response=%s\n", last_response_.c_str());
            return false;
        }
    }
    return true;
}

bool Nbiot::mqttConnect(const char* broker,
                        uint16_t port,
                        uint16_t keepalive_s,
                        bool clean_session,
                        const char* user,
                        const char* pass) {
    if (uart_ == nullptr) return false;

    const bool have_auth = (user != nullptr && user[0] != '\0');

    char cmd[200];
    if (have_auth) {
        // AT+CMQTTCONNECT=<idx>,<addr>,<keepalive>,<clean>,<user>,<pass>
        snprintf(cmd, sizeof(cmd),
                 "AT+CMQTTCONNECT=0,\"tcp://%s:%u\",%u,%u,\"%s\",\"%s\"",
                 broker, port, keepalive_s, clean_session ? 1 : 0,
                 user, pass != nullptr ? pass : "");
    } else {
        snprintf(cmd, sizeof(cmd),
                 "AT+CMQTTCONNECT=0,\"tcp://%s:%u\",%u,%u",
                 broker, port, keepalive_s, clean_session ? 1 : 0);
    }

    if (verbose_) {
        if (have_auth) {
            diag::log("DEBUG", "node.at", "at.command", "data=AT+CMQTTCONNECT=0,\"tcp://%s:%u\",%u,%u,\"<redacted>\",\"<redacted>\"\n", broker, port, keepalive_s, clean_session ? 1 : 0);
        } else {
            diag::log("DEBUG", "node.at", "at.command", "data=%s\n", cmd);
        }
    }
    pollMessages();
    if (operationTimeLeft(30000) < 30000) return false;
    uart_->println(cmd);

    // Espera URC +CMQTTCONNECT: 0,0 (cliente 0, sin error).
    String r = readResponse(30000, "+CMQTTCONNECT:");
    last_response_ = r;
    if (verbose_) {
        String t = r; t.trim();
        diag::log("DEBUG", "node.at", "at.response", "data=%s\n", t.c_str());
    }
    return r.indexOf("+CMQTTCONNECT: 0,0") >= 0;
}

Nbiot::MqttState Nbiot::mqttConnectionState() {
    if (uart_ == nullptr) return MqttState::UNKNOWN;
    pollMessages();
    if (!operationTimeLeft(1)) return MqttState::UNKNOWN;
    // SIM7028 MQTT(S) §3.2.9: la consulta devuelve disc_state, 0 conectado
    // y 1 desconectado. No ejecuta la orden de desconexión ni publica datos.
    uart_->println("AT+CMQTTDISC?");
    const String r = readResponse(3000, "OK");
    last_response_ = r;
    MqttState result = MqttState::UNKNOWN;
    bool complete = false;
    for (unsigned start = 0; start < r.length();) {
        const int newline = r.indexOf('\n', start);
        const unsigned end = newline < 0 ? r.length() : unsigned(newline);
        String line = r.substring(start, end);
        line.trim();
        if (line == "OK") complete = true;
        if (line.indexOf("ERROR") >= 0) return MqttState::UNKNOWN;
        if (line.startsWith("+CMQTTDISC:")) {
            unsigned client = 0, disconnected = 0;
            int consumed = 0;
            if (sscanf(line.c_str(), "+CMQTTDISC: %u , %u %n",
                       &client, &disconnected, &consumed) != 2
                || consumed != int(line.length()) || client != 0
                || disconnected > 1 || result != MqttState::UNKNOWN) {
                return MqttState::UNKNOWN;
            }
            result = disconnected ? MqttState::DISCONNECTED : MqttState::CONNECTED;
        }
        start = end + 1;
    }
    return complete ? result : MqttState::UNKNOWN;
}

bool Nbiot::mqttPublish(const char* topic, const char* payload, uint8_t qos) {
    if (uart_ == nullptr || topic == nullptr || payload == nullptr) return false;
    if (strlen(payload) > kMaxPublishPayloadBytes) {
        last_response_ = "payload exceeds 1024 bytes";
        diag::log("ERROR", "node.nbiot", "nbiot.publish_rejected",
                  "stage=payload_size bytes=%u limit=%u\n",
                  static_cast<unsigned>(strlen(payload)), static_cast<unsigned>(kMaxPublishPayloadBytes));
        return false;
    }

    const auto failed = [&](const char* stage) {
        const String original = last_response_;
        diag::log("ERROR", "node.nbiot", "nbiot.publish_rejected",
                  "stage=%s bytes=%u\n", stage, static_cast<unsigned>(strlen(payload)));
        logNbiotError(stage, original.c_str());
        last_response_ = original;
        return false;
    };
    char cmd[100];

    // Paso 1: definir topic.
    const size_t topic_len = strlen(topic);
    snprintf(cmd, sizeof(cmd),
             "AT+CMQTTTOPIC=0,%u", static_cast<unsigned>(topic_len));
    if (verbose_) diag::log("DEBUG", "node.at", "at.command", "data=%s\n", cmd);
    pollMessages();
    uart_->println(cmd);
    if (!waitPrompt('>', 5000, last_response_)) {
        return failed("topic_prompt");
    }
    uart_->write(reinterpret_cast<const uint8_t*>(topic), topic_len);
    {
        String r = readResponse(5000, "OK");
        last_response_ = r;
        if (r.indexOf("OK") < 0) {
            return failed("topic_accept");
        }
    }

    // Paso 2: definir payload.
    const size_t payload_len = strlen(payload);
    snprintf(cmd, sizeof(cmd),
             "AT+CMQTTPAYLOAD=0,%u", static_cast<unsigned>(payload_len));
    if (verbose_) diag::log("DEBUG", "node.at", "at.command", "data=%s\n", cmd);
    pollMessages();
    uart_->println(cmd);
    if (!waitPrompt('>', 5000, last_response_)) {
        return failed("payload_prompt");
    }
    uart_->write(reinterpret_cast<const uint8_t*>(payload), payload_len);
    {
        String r = readResponse(5000, "OK");
        last_response_ = r;
        if (r.indexOf("OK") < 0) {
            return failed("payload_accept");
        }
    }

    // Paso 3: disparar la publicación.
    snprintf(cmd, sizeof(cmd), "AT+CMQTTPUB=0,%u,60", qos);
    if (verbose_) diag::log("DEBUG", "node.at", "at.command", "data=%s\n", cmd);
    pollMessages();
    uart_->println(cmd);

    // Espera URC +CMQTTPUB: 0,0.
    String r = readResponse(70000, "+CMQTTPUB:");
    last_response_ = r;
    if (verbose_) {
        String t = r; t.trim();
        diag::log("DEBUG", "node.at", "at.response", "data=%s\n", t.c_str());
    }
    if (r.indexOf("+CMQTTPUB: 0,0") >= 0) return true;
    return failed("publish_ack");
}

bool Nbiot::mqttDisconnect() {
    if (uart_ == nullptr) return false;
    // SIM7028 3.2.9. El OK puede preceder al cierre efectivo de la sesión.
    pollMessages();
    if (operationTimeLeft(65000) < 65000) return false;
    uart_->println("AT+CMQTTDISC=0,60");
    last_response_ = readResponse(65000, "+CMQTTDISC:");
    if (last_response_.indexOf("+CMQTTDISC: 0,0") < 0 &&
        mqttConnectionState() == MqttState::CONNECTED) return false;
    sendAT("AT+CMQTTREL=0", "OK", 5000);
    pollMessages();
    if (operationTimeLeft(12000) < 12000) return false;
    uart_->println("AT+CMQTTSTOP");
    last_response_ = readResponse(12000, "+CMQTTSTOP:");
    return last_response_.indexOf("+CMQTTSTOP: 0") >= 0;
}

// El resultado final ocupa su propia línea. Un eco, un campo del perfil
// o un aviso espontáneo pueden contener las mismas letras que el resultado.
bool Nbiot::setupCommand(const char* command, const char* prefix, String& value,
                         uint32_t timeout_ms, bool context, bool multiline) {
    value = "";
    last_response_ = "response_timeout";
    if (!uart_) return false;
    pollMessages();
    timeout_ms = operationTimeLeft(timeout_ms);
    if (!timeout_ms) return false;
    uart_->println(command);
    const uint32_t start = millis();
    String line;
    bool invalid = false;
    bool found = false;
    bool continuation = false;
    while (millis() - start < timeout_ms) {
        if (!uart_->available()) {
            delay(kReadChunkDelayMs);
            continue;
        }
        const int next = readByte();
        if (next < 0) continue;
        if (next != '\n' && next != '\r') {
            if (line.length() >= 512 || !line.concat(static_cast<char>(next))) invalid = true;
            continue;
        }
        line.trim();
        if (line == "OK") {
            invalid |= continuation;
            last_response_ = invalid ? "invalid_setup_response" : "OK";
            return !invalid;
        }
        if (line == "ERROR" || line.startsWith("+CME ERROR:") || line.startsWith("+CMS ERROR:")) {
            last_response_ = line;
            return false;
        }
        if (continuation && line.length() && !line.startsWith("+")) {
            value = line;
            continuation = false;
        } else if (prefix && line.startsWith(prefix)) {
            const char* field = line.c_str() + strlen(prefix);
            bool selected = true;
            if (context) {
                char* end = nullptr;
                const long cid = strtol(field, &end, 10);
                if (end == field) invalid = true;
                while (*end == ' ') ++end;
                if (*end != ',' || cid < 0 || cid > 10) invalid = true;
                selected = cid == 1 && *end == ',';
                if (selected) field = end + 1;
            }
            if (selected) {
                invalid |= found;
                found = true;
                value = field;
                value.trim();
                continuation = multiline && !value.length();
                if (!value.length() && !continuation) invalid = true;
            }
        }
        line = "";
    }
    return false;
}

bool Nbiot::restoreFullFunctionality() {
    String mode;
    const bool acknowledged = setupCommand("AT+CFUN=1", nullptr, mode, 10000);
    const String write_result = last_response_;
    if (!setupCommand("AT+CFUN?", "+CFUN:", mode)) return false;
    if (!(mode == "1")) {
        last_response_ = "radio_not_in_full_functionality";
        return false;
    }
    if (!acknowledged && write_result == "response_timeout") {
        diag::log("INFO", "node.nbiot", "nbiot.radio_functionality_verified", "mode=full acknowledgement=timeout");
        return true;
    }
    if (!acknowledged) last_response_ = write_result;
    return acknowledged;
}

bool Nbiot::ensureFullFunctionality() {
    String mode;
    if (!setupCommand("AT+CFUN?", "+CFUN:", mode)) return false;
    if (mode == "1") return true;
    if (mode == "0" || mode == "4") return restoreFullFunctionality();
    last_response_ = "unknown_radio_functionality";
    return false;
}

namespace {

// Lee el siguiente campo AT entre comillas o sin ellas, incluidos campos vacíos.
bool takeProfileField(String& fields, String& value) {
    fields.trim();
    if (!fields.length()) return false;
    const bool quoted = fields.startsWith("\"");
    const int end = fields.indexOf(quoted ? '"' : ',', quoted ? 1 : 0);
    if (quoted && end < 0) return false;
    const unsigned length = fields.length();
    value = fields.substring(quoted ? 1 : 0, end < 0 ? length : unsigned(end));
    if (!quoted) value.trim();
    const unsigned after = end < 0 ? length : unsigned(end) + (quoted ? 1 : 0);
    fields = fields.substring(after, length);
    fields.trim();
    if (!fields.length()) return true;
    if (!fields.startsWith(",")) return false;
    fields = fields.substring(1, fields.length());
    return true;
}

}  // namespace

bool Nbiot::configureAPN(const char* apn, const char*, const char*) {
    // La autenticación del operador se conserva en la SIM y el módem.
    if (!apn || !*apn || strlen(apn) > 32 || strpbrk(apn, "\"\r\n")) {
        last_response_ = "invalid_apn_profile";
        return false;
    }
    String row, type, current_apn;
    if (!setupCommand("AT+CGDCONT?", "+CGDCONT:", row, 3000, true)) return false;
    if (row.length() && (!takeProfileField(row, type) || !takeProfileField(row, current_apn))) {
        last_response_ = "invalid_pdp_context";
        return false;
    }
    if (!(type == "IP") || strcasecmp(current_apn.c_str(), apn) != 0) {
        bool configured = setupCommand("AT+CFUN=0", nullptr, row, 10000);
        if (configured) {
            char command[64];
            snprintf(command, sizeof(command), "AT+CGDCONT=1,\"IP\",\"%s\"", apn);
            configured = setupCommand(command, nullptr, row);
        }
        const String profile_result = last_response_;
        // Una respuesta perdida al desactivar la radio también requiere restaurarla.
        if (!restoreFullFunctionality()) return false;
        if (!configured) {
            last_response_ = profile_result;
            return false;
        }
    }
    return setupCommand("AT+CEREG=1", nullptr, row, 2000);
}

int8_t Nbiot::getCSQ() {
    String fields;
    if (!setupCommand("AT+CSQ", "+CSQ:", fields, 2000)) return INT8_MIN;
    char signal[3], error_rate[3];
    int consumed = 0;
    if (sscanf(fields.c_str(), "%2[0-9] , %2[0-9] %n", signal, error_rate, &consumed) != 2 ||
        consumed != static_cast<int>(fields.length())) {
        last_response_ = "invalid_signal_response";
        return INT8_MIN;
    }
    const int rssi = atoi(signal), ber = atoi(error_rate);
    if ((rssi > 31 && rssi != 99) || (ber > 7 && ber != 99)) {
        last_response_ = "invalid_signal_response";
        return INT8_MIN;
    }
    return rssi == 99 ? INT8_MIN : static_cast<int8_t>(-113 + 2 * rssi);
}

Nbiot::CeregStatus Nbiot::getCEREG() {
    if (uart_ == nullptr) return CeregStatus::UNKNOWN;
    pollMessages();
    if (!operationTimeLeft(1)) return CeregStatus::UNKNOWN;
    uart_->println("AT+CEREG?");
    const String r = readResponse(2000, "OK");
    last_response_ = r;

    CeregStatus result = CeregStatus::UNKNOWN;
    bool complete = false, found = false;
    for (unsigned start = 0; start < r.length();) {
        const int newline = r.indexOf('\n', start);
        const unsigned end = newline < 0 ? r.length() : unsigned(newline);
        String line = r.substring(start, end);
        line.trim();
        if (line == "OK") complete = true;
        if (line.indexOf("ERROR") >= 0) return CeregStatus::UNKNOWN;
        // La consulta devuelve n,stat; un aviso espontáneo sin n no confirma
        // el resultado de esta consulta. Tampoco basta una respuesta truncada.
        if (line.startsWith("+CEREG:") && line.indexOf(',') >= 0) {
            unsigned mode = 0, stat = 0;
            int consumed = 0;
            if (sscanf(line.c_str(), "+CEREG: %u , %u %n", &mode, &stat, &consumed) != 2
                || mode > 5 || stat > 5 || found
                || (consumed != int(line.length()) && line.c_str()[consumed] != ',')) {
                return CeregStatus::UNKNOWN;
            }
            result = static_cast<CeregStatus>(stat);
            found = true;
        }
        start = end + 1;
    }
    return complete && found ? result : CeregStatus::UNKNOWN;
}

uint32_t Nbiot::readClock() {
    if (uart_ == nullptr) return 0;
    pollMessages();
    if (!operationTimeLeft(1)) return 0;
    uart_->println("AT+CCLK?");
    const String r = readResponse(2000, "OK");
    last_response_ = r;

    // Formato del RTC: +CCLK: "<año>/MM/dd,hh:mm:ss±zz". OJO: el SIM7028
    // devuelve el AÑO CON 4 DÍGITOS ("2026/07/11,...", observado en banco
    // 11-jul-2026 tras sincronizar por NTP), no con 2 como la familia
    // SIM7000. Se parsea el año con %d (2 ó 4 dígitos) y se normaliza.
    // zz = desfase de la hora local en cuartos de hora respecto a UTC.
    const int pos = r.indexOf("+CCLK:");
    if (pos < 0) return 0;
    const int q1 = r.indexOf('"', pos);
    const int q2 = r.indexOf('"', q1 + 1);
    if (q1 < 0 || q2 < 0) return 0;
    const String ts = r.substring(q1 + 1, q2);

    int yy, mo, dd, hh, mi, ss, tz;
    char sign;
    if (sscanf(ts.c_str(), "%d/%2d/%2d,%2d:%2d:%2d%c%2d",
               &yy, &mo, &dd, &hh, &mi, &ss, &sign, &tz) != 8) {
        return 0;
    }

    // Año en 2 dígitos (yy, p.ej. 26) o 4 dígitos (p.ej. 2026). Antes del
    // primer attach el módulo reporta la época GSM (año 80 / 1980): cualquier
    // año fuera de 2020-2079 se trata como hora no válida.
    const int year = (yy < 100) ? (2000 + yy) : yy;
    if (year < 2020 || year > 2079 || mo < 1 || mo > 12 || dd < 1 || dd > 31 ||
        hh < 0 || hh > 23 || mi < 0 || mi > 59 || ss < 0 || ss > 59 ||
        (sign != '+' && sign != '-') || tz < 0 || tz > 96) {
        return 0;
    }

    // Días desde epoch (algoritmo de días civiles, válido 2000-2099).
    static const uint16_t kCumDays[12] =
        {0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334};
    uint32_t days = static_cast<uint32_t>(year - 1970) * 365u +
                    static_cast<uint32_t>((year - 1969) / 4) +  // bisiestos pasados
                    kCumDays[mo - 1] + (dd - 1);
    const bool leap = (year % 4 == 0);  // suficiente en 2000-2099
    if (leap && mo > 2) days += 1;

    uint32_t epoch_local = days * 86400u + hh * 3600u + mi * 60u + ss;

    // A UTC: restar el desfase local (o sumarlo si es negativo).
    const uint32_t tz_s = static_cast<uint32_t>(tz) * 15u * 60u;
    const uint32_t epoch_utc = (sign == '-') ? epoch_local + tz_s : epoch_local - tz_s;
    diag::log("INFO", "node.nbiot", "nbiot.clock_read",
              "rtc=%04d/%02d/%02d,%02d:%02d:%02d%c%02d offset_s=%ld epoch_utc=%lu",
              year, mo, dd, hh, mi, ss, sign, tz,
              static_cast<long>(sign == '-' ? -static_cast<int32_t>(tz_s) : static_cast<int32_t>(tz_s)),
              static_cast<unsigned long>(epoch_utc));
    return epoch_utc;
}

uint32_t Nbiot::ntpSync(const char* server) {
    if (uart_ == nullptr) return 0;

    // SIM7028: la actualización de hora por NTP es AT+CNTP (§8.2.1 del
    // manual AT). NO es CSNTPSTART (familia SIM7500/7600, da ERROR aquí).
    // El test command en banco (11-jul-2026, AT+CNTP=? -> +CNTP: "HOST",
    // (-96~96)) confirmó que ESTE firmware SOLO acepta DOS parámetros:
    //   AT+CNTP=<server>,<time_zone>
    //     time_zone en cuartos de hora (-96..96); 0 = UTC.
    // No hay <cid> ni <mode> (usa el contexto de datos por defecto): las
    // formas de 4 parámetros de otros SIMCom (SIM7080) dan ERROR.
    char cmd[80];
    snprintf(cmd, sizeof(cmd), "AT+CNTP=\"%s\",0", server);
    if (!sendAT(cmd, "OK", 5000)) {
        return 0;  // configuración rechazada (ver last_response_)
    }

    // El SIM7028 confirma la sincronización con +CNTP: 0 (§8.2.1).
    // Puede tardar segundos en contactar el servidor NTP.
    if (verbose_) diag::log("DEBUG", "node.at", "at.command", "data=AT+CNTP");
    pollMessages();
    if (operationTimeLeft(20000) < 20000) return 0;
    uart_->println("AT+CNTP");
    String r = readResponse(20000, "+CNTP:");
    last_response_ = r;
    if (verbose_) {
        String t = r; t.trim();
        diag::log("DEBUG", "node.at", "at.response", "data=%s\n", t.c_str());
    }

    int result = -1;
    char extra = 0;
    const int pos = r.indexOf("+CNTP:");
    const bool valid = pos >= 0 &&
        sscanf(r.c_str() + pos, "+CNTP: %d %c", &result, &extra) == 1;
    const bool accepted = valid && result == 0;
    diag::log(accepted ? "INFO" : "WARNING", "node.nbiot", "nbiot.ntp_result",
              "code=%d accepted=%s requested_timezone_quarters=0",
              valid ? result : -1, accepted ? "true" : "false");
    if (!accepted) return 0;

    // Un RTC con fecha plausible no acredita que el intento NTP haya funcionado.
    return readClock();
}

const char* Nbiot::ceregToString(CeregStatus s) {
    switch (s) {
        case CeregStatus::NOT_REGISTERED:      return "not_registered";
        case CeregStatus::REGISTERED_HOME:     return "registered_home";
        case CeregStatus::SEARCHING:           return "searching";
        case CeregStatus::REGISTRATION_DENIED: return "registration_denied";
        case CeregStatus::UNKNOWN:             return "unknown";
        case CeregStatus::REGISTERED_ROAMING:  return "registered_roaming";
    }
    return "unknown";
}

bool Nbiot::sendAT(const char* cmd, const char* expected, uint32_t timeout_ms) {
    if (uart_ == nullptr) return false;
    pollMessages();
    timeout_ms = operationTimeLeft(timeout_ms);
    if (!timeout_ms) return false;

    if (verbose_) {
        diag::log("DEBUG", "node.at", "at.command", "data=%s\n", cmd);
    }
    uart_->println(cmd);

    const uint32_t start = millis();
    String buffer;
    buffer.reserve(192);

    bool result = (expected == nullptr);

    while ((millis() - start) < timeout_ms) {
        while (uart_->available() && operationTimeLeft(1)) {
            const int c = readByte();
            if (c >= 0) buffer += static_cast<char>(c);
            if (expected != nullptr && buffer.indexOf(expected) >= 0) {
                result = true;
                goto done;
            }
            if (buffer.indexOf("ERROR") >= 0) {
                // Esperamos hasta 800 ms más para que llegue el código
                // completo (+CME ERROR: NN o +CMS ERROR: NN).
                const uint32_t err_start = millis();
                while ((millis() - err_start) < 800 && operationTimeLeft(1)) {
                    if (uart_->available()) {
                        const int c2 = readByte();
                        if (c2 >= 0) buffer += static_cast<char>(c2);
                        if (buffer.endsWith("\r\n") || buffer.endsWith("\n\r")) {
                            break;
                        }
                    }
                    delay(kReadChunkDelayMs);
                }
                result = false;
                goto done;
            }
        }
        delay(kReadChunkDelayMs);
    }

done:
    last_response_ = buffer;
    if (!result) {
        char operation[48];
        size_t n = 0;
        while (cmd[n] && cmd[n] != '=' && cmd[n] != '?' && n < sizeof(operation)-1) { operation[n] = cmd[n]; ++n; }
        operation[n] = 0;
        logNbiotError(operation, buffer.c_str());
    }
    if (verbose_) {
        String t = buffer;
        t.trim();
        if (t.length() == 0) t = "(no response)";
        diag::log("DEBUG", "node.at", "at.response", "data=%s\n", t.c_str());
    }
    return result;
}

String Nbiot::readResponse(uint32_t timeout_ms, const char* terminator) {
    if (uart_ == nullptr) return String();
    timeout_ms = operationTimeLeft(timeout_ms);
    const uint32_t start = millis();
    String buffer;
    buffer.reserve(256);

    auto drain_remaining_line = [&]() {
        const uint32_t extra_start = millis();
        while ((millis() - extra_start) < 600 && operationTimeLeft(1)) {
            while (uart_->available() && operationTimeLeft(1)) {
                const int c = readByte();
                if (c >= 0) buffer += static_cast<char>(c);
                if (buffer.endsWith("\r\n") || buffer.endsWith("\n\r")) {
                    return;
                }
            }
            delay(kReadChunkDelayMs);
        }
    };

    while ((millis() - start) < timeout_ms) {
        while (uart_->available() && operationTimeLeft(1)) {
            const int c = readByte();
            if (c >= 0) buffer += static_cast<char>(c);
            if (terminator != nullptr && buffer.indexOf(terminator) >= 0) {
                // Seguir leyendo hasta el CR/LF de cierre para no truncar
                // el valor que viene después del terminator
                // (p. ej. "+CMQTTSTART: 0\r\n").
                drain_remaining_line();
                return buffer;
            }
            if (buffer.indexOf("ERROR") >= 0) {
                drain_remaining_line();
                logNbiotError(terminator ? terminator : "read_response", buffer.c_str());
                return buffer;
            }
        }
        delay(kReadChunkDelayMs);
    }
    logNbiotError(terminator ? terminator : "read_timeout", buffer.c_str());
    return buffer;
}
namespace {
bool validOperatorCode(const char* value) {
    if (!value) return false;
    const size_t n = strnlen(value, 7);
    return (n == 5 || n == 6) && strspn(value, "0123456789") == n;
}

bool operatorDigit(String& fields, unsigned max, int& out) {
    String value;
    if (!takeProfileField(fields, value) || value.length() != 1) return false;
    const char digit = value.c_str()[0];
    if (digit < '0' || unsigned(digit - '0') > max) return false;
    out = digit - '0';
    return true;
}
}

bool Nbiot::operatorStatus(OperatorStatus& status) {
    status = OperatorStatus{};
    String row;
    if (!setupCommand("AT+COPS?", "+COPS:", row) || !row.length() ||
        row.c_str()[row.length()-1] == ',') return false;
    int mode;
    if (!operatorDigit(row, 2, mode)) return false;
    if (row.length()) {
        int format;
        if (!operatorDigit(row, 2, format)) return false;
        if (row.length()) {
            String name;
            if (!takeProfileField(row, name)) return false;
            if (format == 2 && name.length()) {
                if (!validOperatorCode(name.c_str())) return false;
                memcpy(status.plmn, name.c_str(), name.length()+1);
            }
            if (row.length()) {
                int access;
                if (!operatorDigit(row, 9, access) || row.length()) return false;
            }
        }
    }
    status.mode = mode;
    return true;
}

bool Nbiot::servingPlmn(char out[7]) {
    out[0] = 0;
    OperatorStatus status;
    if (!operatorStatus(status) || status.mode == 2) return false;
    if (status.plmn[0]) {
        memcpy(out, status.plmn, sizeof(status.plmn));
        return true;
    }
    // COPS puede devolver una marca comercial. CPSI identifica la celda por MCC y MNC.
    String row, system, state, network;
    if (!setupCommand("AT+CPSI?", "+CPSI:", row, 4000, false, true) ||
        !takeProfileField(row, system) || !takeProfileField(row, state) ||
        !takeProfileField(row, network) || (!(system == "LTE") && !(system == "NB")) ||
        !(state == "Online") || (network.length() != 6 && network.length() != 7) ||
        network.c_str()[3] != '-') return false;
    char code[7]{};
    memcpy(code, network.c_str(), 3);
    memcpy(code+3, network.c_str()+4, network.length()-4);
    if (!validOperatorCode(code)) return false;
    memcpy(out, code, sizeof(code));
    return true;
}

bool Nbiot::simFingerprint(uint8_t out[16]) {
    String card;
    if (!setupCommand("AT+QCICCID", "+QCICCID:", card)) return false;
    if (card.length() >= 2 && card.c_str()[0] == '"' && card.c_str()[card.length()-1] == '"')
        card = card.substring(1, card.length()-1);
    size_t n = card.length();
    if (n == 20 && (card.c_str()[19] == 'F' || card.c_str()[19] == 'f')) --n;
    if ((n != 19 && n != 20) || strspn(card.c_str(), "0123456789") != n) return false;
    const auto* sha = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    uint8_t digest[32];
    if (!sha || mbedtls_md(sha, reinterpret_cast<const uint8_t*>(card.c_str()), n, digest) != 0) return false;
    memcpy(out, digest, 16);
    return true;
}

Nbiot::SelectionResult Nbiot::selectOperator(const char* plmn) {
    char cmd[32] = "AT+COPS=0";
    if (plmn) {
        if (!validOperatorCode(plmn)) return SelectionResult::ERROR;
        snprintf(cmd, sizeof(cmd), "AT+COPS=1,2,\"%s\",9", plmn);
    }
    String ignored;
    if (setupCommand(cmd, nullptr, ignored, 120000)) return SelectionResult::OK;
    if (last_response_ == "ERROR" || last_response_.startsWith("+CME ERROR:") ||
        last_response_.startsWith("+CMS ERROR:")) return SelectionResult::ERROR;
    return SelectionResult::UNCERTAIN;
}
