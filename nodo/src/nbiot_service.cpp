#include "device_identity.h"
#include "../../shared/diagnostic_log.h"
// ModuLinkr, servicio NB-IoT no bloqueante (implementación)

#include "nbiot_service.h"
#include "mqtt_credentials.h"
#include "nbiot_error.h"
#include "mqtt_identity.h"
#include <mbedtls/platform_util.h>
#include <mbedtls/md.h>
#include <ArduinoJson.h>

#include <cstring>
#include <cstdlib>

#include "nodeclock.h"

namespace {

// Log AT verboso (v2.3). Vuelca los eventos at.command y at.response. Se apagó tras validar el NTP por NB-IoT en banco
// (11-jul-2026); poner a true para volver a depurar el módem.
constexpr bool kAtVerbose = false;
}

bool NbiotService::begin(const Config& cfg) {
    cfg_ = cfg;

    queue_ = xQueueCreate(kQueueDepth, sizeof(PubItem));
    if (queue_ == nullptr) return false;

    telemetry_queue_ = xQueueCreate(1, sizeof(PubItem));
    commands_ = xQueueCreate(4, 768);
    if (telemetry_queue_ && commands_) {
        modem_.setMessageCallback(messageReceived,this);
        state_ = State::UART_INIT;

        // Núcleo 0: el loop de Arduino (mesh LoRa) vive en el núcleo 1.
        if (xTaskCreatePinnedToCore(taskEntry, "nbiot_service",
                /*stack*/ 8192, this, /*prioridad*/ 1, &task_, /*core*/ 0) == pdPASS) return true;
    }
    if (commands_) vQueueDelete(commands_);
    if (telemetry_queue_) vQueueDelete(telemetry_queue_);
    vQueueDelete(queue_);
    commands_ = telemetry_queue_ = queue_ = nullptr;
    state_ = State::IDLE;
    return false;
}

void NbiotService::taskEntry(void* arg) {
    static_cast<NbiotService*>(arg)->run();
}

void NbiotService::run() {
    for (;;) {
        if (state_ == State::BACKOFF) {
            vTaskDelay(pdMS_TO_TICKS(kBackoffMs));
            state_ = State::UART_INIT;
            continue;
        }

        if (!step()) {
            if (mqtt_state_ == Nbiot::MqttState::CONNECTED) {
                mqtt_state_ = Nbiot::MqttState::UNKNOWN;
            }
            diag::log("ERROR", "node.nbiot", "nbiot.state_failed", "state=%s backoff_ms=%lu\n", stateName(state_), static_cast<unsigned long>(kBackoffMs));
            state_ = State::BACKOFF;
            continue;
        }

        // Cadencia base del bucle de la tarea.
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

Nbiot::CeregStatus NbiotService::refreshRegistration() {
    const auto registration = modem_.getCEREG();
    const uint32_t now = millis();
    registration_state_ = registration;
    last_registration_check_ms_ = now;
    const bool failed = registration == Nbiot::CeregStatus::UNKNOWN || registration == Nbiot::CeregStatus::REGISTRATION_DENIED;
    if (!registration_reported_ || registration != reported_registration_ ||
        (failed && uint32_t(now - last_registration_report_ms_) >= kRepeatedStatusLogMs)) {
        registration_reported_ = true;
        reported_registration_ = registration;
        last_registration_report_ms_ = now;
        if (failed) logNbiotError("network_registration", modem_.lastResponse().c_str());
        diag::log("INFO", "node.nbiot", "nbiot.network_status", "state=%s\n", Nbiot::ceregToString(registration));
    }
    return registration;
}

void NbiotService::beginRegistration(bool searching) {
    delivery_receipt_pending_ = false;
    register_start_ms_ = millis();
    search_window_active_ = searching;
    state_ = State::REGISTERING;
}

bool NbiotService::deferMqttCandidate(const char* phase) {
    if (!mqtt_attempt_.pending) return false;
    mqttidentity::deferPending(mqtt_attempt_);
    mqtt_attempt_ = {};
    diag::log("WARNING", "node.nbiot", "nbiot.mqtt_candidate_deferred", "phase=%s", phase);
    if (candidate_initial_) return false;
    candidate_deferred_ = true;
    candidate_deferred_ms_ = millis();
    mqtt_state_ = Nbiot::MqttState::UNKNOWN;
    state_ = State::MQTT_START;
    return true;
}

bool NbiotService::retryPublicTrust() {
    if (public_tls_attempt_ == PublicTlsAttempt::PROBE || public_tls_attempt_ == PublicTlsAttempt::NEXT) {
        public_try_next_ = false;
        public_fallback_old_ = true;
        public_deferred_ = true;
        public_retry_ms_ = millis();
    } else if ((public_plan_current_ && public_trust_.state == mqttidentity::TrustState::PREPARED) ||
               (public_candidate_valid_ && public_trust_.state == mqttidentity::TrustState::ACTIVATED)) {
        if (public_deferred_ && uint32_t(millis() - public_retry_ms_) < kBackoffMs) return false;
        public_try_next_ = true;
        public_fallback_old_ = false;
    } else {
        return false;
    }
    diag::log("WARNING", "node.nbiot", "nbiot.public_tls_retry", "next_authority=%u", public_try_next_ ? 1U : 0U);
    mqtt_attempt_ = {};
    state_ = State::MQTT_START;
    return true;
}

bool NbiotService::startMqtt(bool recovery_check) {
    delivery_receipt_pending_ = false;
    mqtt_attempt_ = {};
    const bool mqtt_stopped = modem_.mqttReset();
    uint8_t deployment_uid[6]; char deployment[13];
    if (!deviceid::deployment(deployment_uid)) return false;
    deviceid::text(deployment_uid, 6, deployment);
    uint32_t utc = nodeclock::epochNow();
    if (!utc) {
        nodeclock::syncIfUnset(modem_.ntpSync());
        utc = nodeclock::epochNow();
    }
    if (!utc || !modem_.setClock(utc)) return false;
    char uid[13]; deviceid::text(deviceid::own().uid, 6, uid);
    auto transaction = mqttidentity::publicTrust();
    if (transaction.request_id != public_trust_.request_id) {
        public_try_next_ = public_fallback_old_ = false;
        public_deferred_ = false;
    }
    if (transaction.deployment != deployment || transaction.device_uid != uid) transaction = {};
    if (!recovery_check && !transaction.retired_ca_file.empty()) {
        public_cleanup_attempt_ms_ = millis();
        if (modem_.removeRetiredPublicAuthority(transaction.retired_ca_file, mqtt_stopped) &&
            mqttidentity::acknowledgeRetiredPublicCa(transaction.request_id, transaction.retired_ca_file)) {
            transaction.retired_ca_file.clear();
        }
    }
    public_trust_ = std::move(transaction);
    public_candidate_valid_ = !public_trust_.next_root_fingerprint.empty() &&
        mqttcredentials::serverRootFingerprint(public_trust_.next_ca, utc) == public_trust_.next_root_fingerprint;
    public_plan_current_ = public_candidate_valid_ && public_trust_.expires_at > utc;
    const auto trust_state = public_trust_.state;
    public_tls_attempt_ = PublicTlsAttempt::NORMAL;
    const bool probe_allowed = public_trust_.retired_ca_file.empty() &&
        (!public_deferred_ || uint32_t(millis() - public_retry_ms_) >= kCandidateRetryMs);
    if (!recovery_check && public_plan_current_ && trust_state == mqttidentity::TrustState::STAGED && probe_allowed)
        public_tls_attempt_ = PublicTlsAttempt::PROBE;
    else if ((public_candidate_valid_ && trust_state == mqttidentity::TrustState::ACTIVATED && !public_fallback_old_) ||
             (!recovery_check && public_plan_current_ && trust_state == mqttidentity::TrustState::PREPARED && public_try_next_))
        public_tls_attempt_ = PublicTlsAttempt::NEXT;
    const auto& authority = public_tls_attempt_ == PublicTlsAttempt::NORMAL ? public_trust_.old_ca : public_trust_.next_ca;
    mqttidentity::Bundle bundle;
    std::string private_key;
    auto loaded = mqttidentity::LoadResult::MISSING;
    const bool try_candidate = !candidate_deferred_ || uint32_t(millis() - candidate_deferred_ms_) >= kCandidateRetryMs;
    if (!recovery_check && try_candidate && public_tls_attempt_ != PublicTlsAttempt::PROBE &&
            trust_state != mqttidentity::TrustState::PROBED) {
        candidate_deferred_ = false;
        loaded = mqttidentity::load(deployment, cfg_.broker, cfg_.port, utc, true, bundle, private_key, authority);
        if (loaded == mqttidentity::LoadResult::INVALID) {
            diag::log("WARNING", "node.nbiot", "nbiot.mqtt_candidate_deferred", "phase=validation");
            candidate_deferred_ = true;
            candidate_deferred_ms_ = millis();
        }
    }
    if (loaded != mqttidentity::LoadResult::READY) {
        loaded = mqttidentity::load(deployment, cfg_.broker, cfg_.port, utc, false, bundle, private_key, authority);
    }
    if (loaded != mqttidentity::LoadResult::READY) {
        if (!recovery_check && public_tls_attempt_ != PublicTlsAttempt::NORMAL) return retryPublicTrust();
        diag::log("ERROR", "node.nbiot", "nbiot.identity_required", "action=commission_usb");
        return false;
    }
    mqtt_attempt_ = bundle.attempt;
    candidate_initial_ = bundle.initial;
    const auto files = bundle.initial ? Nbiot::IdentityFiles::INITIAL :
        mqtt_attempt_.pending ? Nbiot::IdentityFiles::RENEWAL : Nbiot::IdentityFiles::ACTIVE;
    const bool installed = modem_.loadClientIdentity(bundle.certificate.c_str(), private_key.c_str(),
        bundle.server_ca.c_str(), uid, bundle.slot, bundle.uploaded, files);
    mbedtls_platform_zeroize(&private_key[0], private_key.size());
    if (!installed) {
        if (!recovery_check && !mqtt_attempt_.pending && public_tls_attempt_ != PublicTlsAttempt::NORMAL)
            return retryPublicTrust();
        return !recovery_check && deferMqttCandidate("material");
    }
    if (!authority.empty() && authority != bundle.server_ca && !modem_.loadPublicServerAuthority(authority.c_str()))
        return !recovery_check && retryPublicTrust();
    mqtt_root_ = authority.empty() ? bundle.server_ca : authority;
    mqtt_fingerprint_ = bundle.fingerprint;
    if (mqtt_attempt_.pending && !mqttidentity::uploaded(mqtt_attempt_)) return deferMqttCandidate("storage");
    if (!modem_.mqttBegin(cfg_.client_id, cfg_.tls)) {
        logNbiotError("mqtt_start", modem_.lastResponse().c_str());
        if (!recovery_check && public_tls_attempt_ != PublicTlsAttempt::NORMAL) return retryPublicTrust();
        return !recovery_check && deferMqttCandidate("start");
    }
    if (!recovery_check) state_ = State::MQTT_CONNECT;
    return true;
}

bool NbiotService::step() {
    // El módem puede seguir ejecutando COPS después de un reinicio del Atom.
    // La tarea serie termina la vuelta a automático antes de retomar el servicio.
    if (state_ == State::UART_INIT) {
        if (operator_recovery_.waitBeforeUart()) return true;
    } else if (state_ != State::SIM_CHECK && !operator_recovery_.resume(modem_)) {
        return true;
    }
    // El registro se comprueba aunque MQTT esté listo o en reconexión. Cada
    // reporte LoRa debe conservar la edad de la comprobación real del módem.
    if ((state_ == State::READY || state_ == State::MQTT_START
         || state_ == State::MQTT_CONNECT)
        && uint32_t(millis() - last_registration_check_ms_) >= kMqttCheckMs) {
        const auto registration = refreshRegistration();
        if (registration == Nbiot::CeregStatus::UNKNOWN) {
            mqtt_state_ = Nbiot::MqttState::UNKNOWN;
            csq_dbm_ = INT8_MIN;
            return false;
        }
        if (!isRegistered(registration)) {
            mqtt_state_ = Nbiot::MqttState::DISCONNECTED;
            beginRegistration(registration == Nbiot::CeregStatus::SEARCHING);
            return true;
        }
    }
    switch (state_) {
        case State::UART_INIT: {
            delivery_receipt_pending_ = false;
            registration_state_ = Nbiot::CeregStatus::UNKNOWN;
            mqtt_state_ = Nbiot::MqttState::UNKNOWN;
            csq_dbm_ = INT8_MIN;
            diag::log("INFO", "node.nbiot", "nbiot.uart_opening", "modem=SIM7028\n");
            if (!modem_.begin(*cfg_.uart, cfg_.rx_pin, cfg_.tx_pin,
                              cfg_.baudrate)) {
                return false;
            }
            modem_.setVerbose(kAtVerbose);  // traza AT (depuración TLS, v2.3)
            state_ = State::SIM_CHECK;
            return true;
        }

        case State::SIM_CHECK: {
            if (!modem_.ensureFullFunctionality()) {
                logNbiotError("radio_functionality", modem_.lastResponse().c_str());
                return false;
            }
            if (!modem_.isSimReady()) {
                logNbiotError("sim_ready", modem_.lastResponse().c_str());
                return false;
            }
            diag::log("INFO", "node.nbiot", "nbiot.sim_ready", "state=ready");
            state_ = State::APN_CONFIG;
            return true;
        }

        case State::APN_CONFIG: {
            if (!modem_.configureAPN(cfg_.apn, cfg_.user, cfg_.pass)) {
                logNbiotError("apn_config", modem_.lastResponse().c_str());
                return false;
            }
            // v2.1: la hora de red NITZ (AT+CTZU / CCLK) sale del diseño;
            // nunca la entregó el operador en banco. La hora viene del
            // gateway (nodeclock) y, como último recurso, del NTP bajo
            // demanda en READY (frame-format.md §13.4).
            beginRegistration(false);
            return true;
        }

        case State::REGISTERING: {
            const auto creg = refreshRegistration();
            const String registration_response = modem_.lastResponse();
            csq_dbm_ = modem_.getCSQ();
            if (isRegistered(creg)) {
                diag::log("INFO", "node.nbiot", "nbiot.network_registered", "response=%s\n", Nbiot::ceregToString(creg));
                state_ = State::MQTT_START;
                return true;
            }
            if (creg == Nbiot::CeregStatus::SEARCHING && !search_window_active_) {
                register_start_ms_ = millis();
            }
            search_window_active_ = creg == Nbiot::CeregStatus::SEARCHING;
            const uint32_t elapsed = millis() - register_start_ms_;
            if (elapsed >= kRegisterLimitMs) {
                if (creg != Nbiot::CeregStatus::SEARCHING) {
                    logNbiotError("network_registration_timeout", registration_response.c_str());
                    return false;
                }
                diag::log("WARNING", "node.nbiot", "nbiot.network_search_continues",
                          "state=searching elapsed_ms=%lu", static_cast<unsigned long>(elapsed));
                uint8_t deployment[6];
                if (deviceid::deployment(deployment) && operator_recovery_.onSearchTimeout(modem_, deployment)) {
                    const bool connected = startMqtt(true) && modem_.mqttConnect(cfg_.broker, cfg_.port, 300, true);
                    operator_recovery_.finishTransportCheck(modem_, connected);
                    mqtt_state_ = Nbiot::MqttState::DISCONNECTED;
                    beginRegistration(false);
                    return true;
                }
                register_start_ms_ = millis();
            }
            vTaskDelay(pdMS_TO_TICKS(kRegisterPollMs));
            return true;
        }

        case State::MQTT_START:
            return startMqtt(false);

        case State::MQTT_CONNECT: {
            uint8_t deployment_uid[6];
            if (!deviceid::deployment(deployment_uid) || deviceid::blocked(deviceid::address())) return false;
            char deployment[13]; deviceid::text(deployment_uid,6,deployment);
            snprintf(identity_batch_topic_,sizeof(identity_batch_topic_),"modulinkr/v2/%s/%u/telemetry",deployment,deviceid::address());
            snprintf(identity_command_topic_,sizeof(identity_command_topic_),"modulinkr/v2/%s/%u/cmd",deployment,deviceid::address());
            snprintf(receipt_topic_, sizeof(receipt_topic_), "modulinkr/v2/%s/%u/telemetry/receipt", deployment, deviceid::address());
            cfg_.topic_batch=identity_batch_topic_; cfg_.topic_commands=identity_command_topic_;
            const bool probe = public_tls_attempt_ == PublicTlsAttempt::PROBE;
            const bool adopting = public_tls_attempt_ == PublicTlsAttempt::NEXT &&
                public_trust_.state == mqttidentity::TrustState::PREPARED;
            const auto plan_expired = [&] {
                const auto now = nodeclock::epochNow();
                return !now || now >= public_trust_.expires_at;
            };
            if ((probe || adopting) && plan_expired()) return retryPublicTrust();
            const uint16_t port = probe ? public_trust_.probe_port : cfg_.port;
            if (!modem_.mqttConnect(cfg_.broker, port, 300, true)) {
                logNbiotError("mqtt_connect", modem_.lastResponse().c_str());
                if (probe || public_tls_attempt_ == PublicTlsAttempt::NEXT) return retryPublicTrust();
                if (!mqtt_attempt_.pending && retryPublicTrust()) return true;
                return deferMqttCandidate("connect");
            }
            if ((probe || adopting) && plan_expired()) return retryPublicTrust();
            if (probe) {
                if (!mqttidentity::recordPublicTrust(public_trust_.request_id, mqttidentity::TrustState::PROBED,
                                                     mqtt_fingerprint_)) return retryPublicTrust();
                state_ = State::MQTT_START;
                return true;
            }
            if (!subscribeApplicationTopics()) {
                logNbiotError("mqtt_subscribe",modem_.lastResponse().c_str());
                if (!mqtt_attempt_.pending && public_tls_attempt_ == PublicTlsAttempt::NEXT) return retryPublicTrust();
                return deferMqttCandidate("application_subscription");
            }
            if (!identity_transport_.connected(modem_, deployment, deviceid::address(), mqtt_root_)) {
                if (!mqtt_attempt_.pending && public_tls_attempt_ == PublicTlsAttempt::NEXT) return retryPublicTrust();
                return deferMqttCandidate("identity_subscription");
            }
            if (!mqttidentity::connected(mqtt_attempt_)) return deferMqttCandidate("commit");
            if (public_plan_current_ && public_trust_.state == mqttidentity::TrustState::PROBED && !plan_expired() &&
                !mqttidentity::recordPublicTrust(public_trust_.request_id, mqttidentity::TrustState::PREPARED,
                                                 mqtt_fingerprint_)) return false;
            if (adopting && plan_expired()) return retryPublicTrust();
            if (adopting &&
                !mqttidentity::recordPublicTrust(public_trust_.request_id, mqttidentity::TrustState::ACTIVATED,
                                                 mqtt_fingerprint_)) return false;
            mqtt_attempt_ = {};
            diag::log("INFO", "node.nbiot", "nbiot.mqtt_ready", "host=%s port=%u transport=%s\n", cfg_.broker, cfg_.port, cfg_.tls ? "tls" : "tcp");
            last_csq_ms_ = millis();
            last_mqtt_check_ms_ = millis();
            mqtt_state_ = Nbiot::MqttState::CONNECTED;
            state_ = State::READY;
            return true;
        }

        case State::READY: {
            modem_.pollMessages();
            if (delivery_receipt_pending_) {
                delivery_receipt_pending_ = false;
                uint8_t deployment[6];
                if (cfg_.tls && deviceid::deployment(deployment)) {
                    operator_recovery_.confirmedDelivery(modem_, deployment);
                }
            }
            const uint32_t epoch = nodeclock::epochNow();
            const bool retry_probe = public_candidate_valid_ && public_trust_.state == mqttidentity::TrustState::STAGED && epoch &&
                public_trust_.expires_at > epoch && public_deferred_ && uint32_t(millis() - public_retry_ms_) >= kCandidateRetryMs;
            const bool retry_cleanup = !public_trust_.retired_ca_file.empty() &&
                uint32_t(millis() - public_cleanup_attempt_ms_) >= kCandidateRetryMs;
            if (identity_transport_.tick(modem_, epoch) || retry_probe || retry_cleanup ||
                (candidate_deferred_ && uint32_t(millis() - candidate_deferred_ms_) >= kCandidateRetryMs)) {
                candidate_deferred_ = false;
                state_ = State::MQTT_START;
                return true;
            }
            // Se consulta incluso sin muestras pendientes, en la tarea del módem.
            if (uint32_t(millis() - last_mqtt_check_ms_) >= kMqttCheckMs) {
                mqtt_state_ = modem_.mqttConnectionState();
                last_mqtt_check_ms_ = millis();
                const auto mqtt = mqtt_state_;
                if (!mqtt_reported_ || mqtt != reported_mqtt_ || (mqtt != Nbiot::MqttState::CONNECTED &&
                    uint32_t(last_mqtt_check_ms_ - last_mqtt_report_ms_) >= kRepeatedStatusLogMs)) {
                    mqtt_reported_ = true;
                    reported_mqtt_ = mqtt;
                    last_mqtt_report_ms_ = last_mqtt_check_ms_;
                    diag::log("INFO", "node.nbiot", "nbiot.mqtt_status", "state=%s\n", mqtt == Nbiot::MqttState::CONNECTED ? "connected" :
                                  mqtt == Nbiot::MqttState::DISCONNECTED ? "disconnected" : "unknown");
                    if (mqtt != Nbiot::MqttState::CONNECTED)
                        logNbiotError("mqtt_status", modem_.lastResponse().c_str());
                }
                if (mqtt == Nbiot::MqttState::DISCONNECTED) {
                    state_ = State::MQTT_START;
                    return true;
                }
            }
            // Publicaciones pendientes.
            PubItem item{nullptr, 0};
            // Solo hay un lote en vuelo. Su plaza sigue disponible mientras los catálogos esperan autorización.
            const bool telemetry = telemetry_queue_ && xQueueReceive(telemetry_queue_, &item, 0) == pdTRUE;
            if (telemetry || xQueueReceive(queue_, &item, 0) == pdTRUE) {
                if (item.batch_id && !startBatchPublish(item.batch_id)) {
                    free(item.json);
                    return true;
                }
                const auto finishItem = [&](bool published = false) {
                    setBatchState(item.batch_id, BatchState::FINISHED);
                    if (item.ttl_ms) {
                        std::lock_guard<std::mutex> lock(batch_mutex_);
                        if (tracked_message_ticket_ == item.ticket)
                            tracked_message_state_ = published ? MessageState::PUBLISHED : MessageState::FAILED;
                    }
                    free(item.json);
                    item.json = nullptr;
                };
                const auto discardExpired = [&] {
                    if (!item.ttl_ms || uint32_t(millis() - item.queued_at_ms) < item.ttl_ms) return false;
                    diag::log("INFO", "node.nbiot", "nbiot.message_expired", "ticket=%lu ttl_ms=%lu",
                              static_cast<unsigned long>(item.ticket), static_cast<unsigned long>(item.ttl_ms));
                    finishItem();
                    return true;
                };
                const auto requeue = [&] {
                    if (discardExpired()) return;
                    setBatchState(item.batch_id, BatchState::QUEUED);
                    if (xQueueSend(telemetry ? telemetry_queue_ : queue_, &item, 0) != pdTRUE) {
                        finishItem();
                        ++published_err_;
                    }
                    item.json = nullptr;
                };
                if (!discardExpired()) {
                    const auto permission = identity_transport_.custody(modem_, item.topic, item.json);
                    if (permission == MqttIdentityTransport::Permission::PENDING) {
                        requeue();
                    } else if (permission == MqttIdentityTransport::Permission::DENIED) {
                        finishItem();
                        ++published_err_;
                    }
                }
                if (item.json && !discardExpired()) {
                    bool ok = modem_.mqttPublish(item.topic[0] ? item.topic : cfg_.topic_batch, item.json, 1);
                    String publish_response = modem_.lastResponse();
                    if (!ok) {
                        mqtt_state_ = modem_.mqttConnectionState();
                        last_mqtt_check_ms_ = millis();
                    }
                    if (!ok && mqtt_state_ == Nbiot::MqttState::DISCONNECTED) {
                        // Sesión caída: un intento de reconexión y reintento.
                        diag::log("WARNING", "node.nbiot", "nbiot.mqtt_session_lost", "reconnecting=true\n");
                        state_ = State::MQTT_CONNECT;
                        if (modem_.mqttConnect(cfg_.broker, cfg_.port, 300, true)) {
                            last_mqtt_check_ms_ = millis();
                            mqtt_state_ = Nbiot::MqttState::CONNECTED;
                            if (!subscribeApplicationTopics()) {
                                state_=State::MQTT_START;
                                finishItem();
                                return true;
                            }
                            char deployment[13]; uint8_t deployment_uid[6];
                            if (!deviceid::deployment(deployment_uid)) { finishItem(); return false; }
                            deviceid::text(deployment_uid, 6, deployment);
                            if (!identity_transport_.connected(modem_, deployment, deviceid::address(), mqtt_root_)) { finishItem(); return false; }
                            state_ = State::READY;
                            if (discardExpired()) return true;
                            const auto permission = identity_transport_.custody(modem_, item.topic, item.json);
                            if (permission == MqttIdentityTransport::Permission::PENDING) {
                                requeue();
                                return true;
                            }
                            if (permission == MqttIdentityTransport::Permission::DENIED) {
                                finishItem();
                                ++published_err_;
                                return true;
                            }
                            if (discardExpired()) return true;
                            ok = modem_.mqttPublish(item.topic[0] ? item.topic : cfg_.topic_batch, item.json, 1);
                            publish_response = modem_.lastResponse();
                        } else {
                            logNbiotError("mqtt_reconnect", modem_.lastResponse().c_str());
                        }
                    }
                    if (ok) {
                        mqtt_state_ = Nbiot::MqttState::CONNECTED;
                        published_ok_ = published_ok_ + 1;
                        if (item.ticket && !item.ttl_ms) last_message_published_ = item.ticket;
                        // El módem confirma el transporte. El recibo de la VM llega por otro tema.
                        if(item.batch_id) last_published_batch_id_ = item.batch_id;
                        diag::log("INFO", "node.nbiot", "nbiot.batch_published", "id=%lu bytes=%u published=%lu\n", static_cast<unsigned long>(item.batch_id), static_cast<unsigned>(strlen(item.json)), static_cast<unsigned long>(published_ok_));
                    } else {
                        // No se confirma: el batch sigue en el outbox y el loop
                        // lo reintentará (el backend deduplica por origin/ts/seq).
                        published_err_ = published_err_ + 1;
                        diag::log("ERROR", "node.nbiot", "nbiot.batch_publish_failed", "id=%lu errors=%lu bytes=%u\n", static_cast<unsigned long>(item.batch_id), static_cast<unsigned long>(published_err_), static_cast<unsigned>(strlen(item.json)));
                        logNbiotError("batch_publish", publish_response.c_str());
                    }
                    finishItem(ok);
                    if (!ok) return false;  // reevalúa la sesión desde el principio
                }
            }

            // Intento NTP encolado (último recurso de hora, se pide desde
            // batchTick cuando va a publicar sin reloj). Bloquea esta
            // tarea unos segundos; el mesh LoRa (núcleo 1) no se entera.
            if (ntp_pending_ && !nodeclock::synced()) {
                const uint32_t epoch = modem_.ntpSync();
                ntp_last_try_ms_ = millis();
                if (epoch != 0) {
                    nodeclock::sync(epoch);
                    diag::log("INFO", "node.nbiot", "nbiot.ntp_synchronized", "epoch=%lu\n", static_cast<unsigned long>(epoch));
                } else {
                    logNbiotError("ntp", modem_.lastResponse().c_str());
                }
                ntp_pending_ = false;
            } else if (ntp_pending_) {
                ntp_pending_ = false;  // alguien más sincronizó entre medias
            }

            // Refresco periódico de CSQ.
            if ((millis() - last_csq_ms_) >= kCsqRefreshMs) {
                last_csq_ms_ = millis();
                csq_dbm_ = modem_.getCSQ();
            }
            return true;
        }

        case State::IDLE:
        case State::BACKOFF:
        default:
            return true;
    }
}

uint8_t NbiotService::csqRaw() const {
    const int8_t dbm = csq_dbm_;
    if (dbm == INT8_MIN || dbm == 0) return 0xFF;
    // Inversa de la conversión del driver: dBm = -113 + 2*csq.
    const int raw = (dbm + 113) / 2;
    if (raw < 0 || raw > 31) return 0xFF;
    return static_cast<uint8_t>(raw);
}

void NbiotService::requestNtpSync() {
    if (ntp_pending_) return;
    const uint32_t last = ntp_last_try_ms_;
    if (last != 0 && (millis() - last) < kNtpCooldownMs) return;
    ntp_pending_ = true;
}

bool NbiotService::subscribeApplicationTopics() {
    return (!cfg_.topic_commands || !*cfg_.topic_commands || modem_.mqttSubscribe(cfg_.topic_commands))
        && modem_.mqttSubscribe(receipt_topic_);
}

bool NbiotService::publish(const char* json, uint32_t batch_id, uint16_t expected_mask) {
    if (!telemetry_queue_ || !json || !batch_id || !expected_mask) return false;
    const size_t length = strnlen(json, Nbiot::kMaxPublishPayloadBytes + 1);
    if (!length || length > Nbiot::kMaxPublishPayloadBytes) return false;
    char* copy = strdup(json);
    if (!copy) return false;
    uint8_t digest[32];
    const auto* sha = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!sha || mbedtls_md(sha, reinterpret_cast<const uint8_t*>(copy), length, digest)) {
        free(copy);
        return false;
    }
    char encoded[65];
    deviceid::text(digest, sizeof(digest), encoded);
    PubItem item{copy, batch_id};
    // La tarea del módem adquiere el mismo bloqueo antes de transmitir.
    std::lock_guard<std::mutex> lock(batch_mutex_);
    if (batch_state_ != BatchState::FINISHED || xQueueSend(telemetry_queue_, &item, 0) != pdTRUE) {
        free(copy);
        return false;
    }
    receipt_batch_id_ = batch_id;
    memcpy(receipt_digest_, encoded, sizeof(encoded));
    expected_mask_ = expected_mask;
    stored_mask_ = 0;
    batch_started_ = false;
    batch_state_ = BatchState::QUEUED;
    return true;
}

bool NbiotService::startBatchPublish(uint32_t batch_id) {
    std::lock_guard<std::mutex> lock(batch_mutex_);
    if (receipt_batch_id_ != batch_id || batch_state_ != BatchState::QUEUED) return false;
    batch_state_ = BatchState::SENDING;
    batch_started_ = true;
    return true;
}

void NbiotService::setBatchState(uint32_t batch_id, BatchState state) {
    if (!batch_id) return;
    std::lock_guard<std::mutex> lock(batch_mutex_);
    if (receipt_batch_id_ == batch_id) batch_state_ = state;
}

bool NbiotService::batchPublishFinished(uint32_t batch_id) {
    std::lock_guard<std::mutex> lock(batch_mutex_);
    if (!batch_id || receipt_batch_id_ != batch_id) return false;
    if (batch_state_ == BatchState::QUEUED && !ready()) batch_state_ = BatchState::FINISHED;
    return batch_state_ == BatchState::FINISHED;
}

uint16_t NbiotService::storedBatchMask(uint32_t batch_id) {
    std::lock_guard<std::mutex> lock(batch_mutex_);
    return batch_id && batch_id == receipt_batch_id_ ? stored_mask_ : 0;
}

void NbiotService::receiveBatchReceipt(const char* json) {
    JsonDocument receipt;
    if (deserializeJson(receipt, json)) return;
    const JsonString schema = receipt["schema_version"].as<JsonString>();
    const JsonString digest = receipt["digest"].as<JsonString>();
    const JsonVariantConst stored = receipt["stored_mask"];
    if (schema.size() != 3 || memcmp(schema.c_str(), "4.0", 3) || digest.size() != 64
        || !stored.is<uint16_t>() || stored.as<uint16_t>() == 0) return;

    std::lock_guard<std::mutex> lock(batch_mutex_);
    const uint16_t mask = stored.as<uint16_t>();
    if (receipt_batch_id_ && (mask & expected_mask_) == mask && !memcmp(receipt_digest_, digest.c_str(), 64)) {
        if (!stored_mask_ && batch_started_ && state_ == State::READY) delivery_receipt_pending_ = true;
        stored_mask_ |= mask;
    }
}

void NbiotService::messageReceived(const char* topic,const char* json,void* context) {
    auto& service=*static_cast<NbiotService*>(context);
    if (!topic || !json) return;
    if (*service.receipt_topic_ && !strcmp(topic, service.receipt_topic_)) {
        service.receiveBatchReceipt(json);
        return;
    }
    if (service.identity_transport_.receive(topic, json)) return;
    if(!service.cfg_.topic_commands || strcmp(topic,service.cfg_.topic_commands)!=0 || !service.commands_) return;
    char message[768]={};
    if(strlen(json)>=sizeof(message)) return;
    strcpy(message,json);
    if(xQueueSend(service.commands_,message,0)!=pdTRUE)
        diag::log("WARNING","node.command","command.queue_full","capacity=4");
    else
        diag::log("INFO","node.command","command.received","bytes=%u",static_cast<unsigned>(strlen(json)));
}
bool NbiotService::receiveCommand(char* out,size_t capacity) {
    if(!commands_ || capacity<768) return false;
    return xQueueReceive(commands_,out,0)==pdTRUE;
}
bool NbiotService::publishMessage(const char* topic,const char* json,uint32_t* ticket,uint32_t ttl_ms) {
    if(!queue_ || !topic || !*topic || strlen(topic)>=80 || !json) return false;
    char* copy=strdup(json); if(!copy) return false;
    PubItem item{copy,0}; strcpy(item.topic,topic);
    item.ticket=++next_message_ticket_;
    if(!item.ticket) item.ticket=++next_message_ticket_;
    item.queued_at_ms=millis();
    item.ttl_ms=ttl_ms;
    std::lock_guard<std::mutex> lock(batch_mutex_);
    if(xQueueSend(queue_,&item,0)!=pdTRUE) { free(copy); return false; }
    if (ttl_ms) {
        tracked_message_ticket_ = item.ticket;
        tracked_message_state_ = MessageState::PENDING;
    }
    if(ticket) *ticket=item.ticket;
    return true;
}

NbiotService::MessageState NbiotService::messageState(uint32_t ticket) {
    std::lock_guard<std::mutex> lock(batch_mutex_);
    return ticket && ticket == tracked_message_ticket_ ? tracked_message_state_ : MessageState::FAILED;
}

const char* NbiotService::stateName(State s) {
    switch (s) {
        case State::IDLE:         return "idle";
        case State::UART_INIT:    return "uart_init";
        case State::SIM_CHECK:    return "sim_check";
        case State::APN_CONFIG:   return "apn_config";
        case State::REGISTERING:  return "registering";
        case State::MQTT_START:   return "mqtt_start";
        case State::MQTT_CONNECT: return "mqtt_connect";
        case State::READY:        return "ready";
        case State::BACKOFF:      return "backoff";
    }
    return "?";
}
