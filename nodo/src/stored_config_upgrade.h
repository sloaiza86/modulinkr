#pragma once
#include <ArduinoJson.h>
#include <cstdlib>
#include <cstring>

namespace storedconfig {
inline bool normalize(char*& text, size_t& length) {
    JsonDocument doc;
    if (deserializeJson(doc, text)) return false;
    const bool previous = std::strcmp(doc["schema_version"] | "", "3.3") == 0;
    if (!previous && std::strcmp(doc["schema_version"] | "", "3.4") != 0 && std::strcmp(doc["schema_version"] | "", "3.5") != 0 && std::strcmp(doc["schema_version"] | "", "3.6") != 0 && std::strcmp(doc["schema_version"] | "", "3.7") != 0) return false;
    JsonObject lora = doc["transport"]["lora"];
    JsonObject mesh = doc["transport"]["mesh"];
    if (lora.isNull() || mesh.isNull()) return false;
    if (previous) {
    if (lora["max_ttl"].isNull()) lora["max_ttl"] = mesh["max_ttl"];
    else if (!mesh["max_ttl"].isNull() && lora["max_ttl"].as<int>() != mesh["max_ttl"].as<int>()) return false;
    mesh.remove("max_ttl");
    }
    JsonObject nb = doc["transport"]["nbiot"];
    if (!nb.isNull()) {
        JsonObject mqtt = doc["transport"]["mqtt"].as<JsonObject>();
        if (mqtt.isNull()) mqtt = doc["transport"]["mqtt"].to<JsonObject>();
        const char* oldKeys[] = {"mqtt_broker", "mqtt_port", "tls", "mqtt_user", "mqtt_pass"};
        const char* keys[] = {"host", "port", "tls", "user", "password"};
        for (unsigned i = 0; i < 5; ++i) {
            if (nb[oldKeys[i]].isNull()) continue;
            if (!mqtt[keys[i]].isNull() && mqtt[keys[i]] != nb[oldKeys[i]]) return false;
            mqtt[keys[i]] = nb[oldKeys[i]];
            nb.remove(oldKeys[i]);
        }
        mqtt.remove("user"); mqtt.remove("password");
        mqtt["tls"] = true;
        mqtt["authentication"] = "client_certificate";
    }
    doc["schema_version"] = "3.8";
    for (JsonObject device : doc["modbus"]["devices"].as<JsonArray>()) {
        JsonObject addressing = device["addressing"];
        if (!device["slave_id"].isNull() && !addressing["desired_slave_id"].isNull() && device["slave_id"] != addressing["desired_slave_id"]) return false;
        if (device["slave_id"].isNull()) device["slave_id"] = addressing["desired_slave_id"];
        device.remove("addressing");
        if (previous) for (const char* group : {"reads", "writes"}) {
            for (JsonObject entry : device[group].as<JsonArray>()) {
                const char* unit = entry["unit"] | "";
                if (std::strcmp(unit, "C") == 0) entry["unit"] = "°C";
                else if (std::strcmp(unit, "%RH") == 0) entry["unit"] = "% HR";
            }
        }
    }
    const size_t size = measureJson(doc);
    char* replacement = static_cast<char*>(std::malloc(size + 1));
    if (!replacement) return false;
    if (serializeJson(doc, replacement, size + 1) != size) { std::free(replacement); return false; }
    std::free(text);
    text = replacement;
    length = size;
    return true;
}
}
