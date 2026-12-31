// Renovación y autorización de custodia por la sesión MQTT autenticada.
#pragma once
#include "nbiot.h"
#include "mqtt_identity.h"
#include <string>
#include <vector>

class MqttIdentityTransport {
public:
    enum class Permission { ALLOWED, PENDING, DENIED };
    bool connected(Nbiot& modem, const char* deployment, uint8_t publisher, const std::string& server_ca = {});
    bool receive(const char* topic, const char* payload);
    bool tick(Nbiot& modem, uint32_t epoch);
    Permission custody(Nbiot& modem, const char* topic, const char* payload);
private:
    struct Grant { unsigned owner; std::string uid; };
    std::string base_, deployment_, server_ca_, command_topic_, identity_response_, custody_response_;
    uint8_t publisher_ = 0;
    std::vector<Grant> grants_;
    std::string custody_request_, custody_uid_;
    unsigned custody_owner_ = 0;
    uint32_t custody_sent_ = 0, renewal_sent_ = 0, receiving_since_ = 0;
    std::string manual_request_, manual_uid_, manual_expected_;
    uint32_t manual_sent_ = 0, manual_received_ = 0;
    mqttidentity::PublicTrust trust_request_;
    std::string trust_payload_;
    uint32_t trust_sent_ = 0, last_epoch_ = 0;
    std::string digest_, fragment_request_;
    unsigned total_bytes_ = 0;
    std::vector<std::string> parts_;
    bool credential_ready_ = false;
};
