#pragma once

#include <ArduinoJson.h>
#include <cstddef>
#include <cstdint>
#include <cstdio>

namespace remoteconfig {

inline bool readPublic(const char* text, size_t length, JsonDocument& doc) {
    if (deserializeJson(doc, text, length) || !doc.is<JsonObject>()) return false;
    JsonObject transport = doc["transport"];
    if (transport.isNull()) return false;
    doc["lora"]["security"].as<JsonObject>().remove("key");
    transport["lora"]["security"].as<JsonObject>().remove("key");
    JsonObject cellular = transport["nbiot"];
    for (const auto* field : {"apn_user", "apn_pass", "mqtt_user", "mqtt_pass"}) cellular.remove(field);
    JsonObject mqtt = transport["mqtt"];
    mqtt.remove("user");
    mqtt.remove("password");
    return true;
}

inline bool restore(JsonObject object, const char* field, const char* stored, bool confidential) {
    JsonVariantConst value = object[field];
    if (!value.isNull() && !value.is<const char*>()) return false;
    const char* incoming = value | "";
    if (*incoming) return confidential;
    if (*stored) return object[field].set(stored);
    return true;
}

inline bool restoreForWrite(JsonDocument& doc, bool confidential, bool security_enabled,
                            const uint8_t* key, const char* apn_user, const char* apn_pass) {
    JsonObject transport = doc["transport"];
    if (transport.isNull()) return false;
    JsonObject security = transport["lora"]["security"];
    if (!security.isNull()) {
        char stored_key[33] = {};
        if (security_enabled && (security["enabled"] | false)) {
            for (size_t i = 0; i < 16; ++i) snprintf(stored_key + 2 * i, 3, "%02x", unsigned(key[i]));
        }
        // La cadena se copia al documento antes de salir de este ámbito.
        if (!restore(security, "key", stored_key, confidential)) return false;
    }
    JsonObject cellular = transport["nbiot"];
    return (cellular.isNull() || (restore(cellular, "apn_user", apn_user, confidential)
            && restore(cellular, "apn_pass", apn_pass, confidential))) && !doc.overflowed();
}

}
