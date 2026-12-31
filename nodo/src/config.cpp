// ModuLinkr, carga y validación del config.json (implementación)

#include "config.h"
#include "lora_region.h"
#include "catalog_transport.h"
#include "unit_label.h"

#include <ArduinoJson.h>
#include <cstring>
#include <cstdio>
#include <math.h>

namespace cfg {

namespace {

// Solo se usa el valor predeterminado si falta el campo. Un cero interior
// truncaría la cadena al copiarla en la configuración activa.
const char* textField(JsonVariantConst field, const char* fallback = nullptr) {
    if (field.isUnbound()) return fallback;
    const JsonString value = field.as<JsonString>();
    return value.c_str() && value.size() == strlen(value.c_str()) ? value.c_str() : nullptr;
}

// Copia segura de un string JSON a un buffer fijo.
bool copyStr(char* dst, size_t cap, const char* src, size_t max_len) {
    if (src == nullptr) return false;
    const size_t n = strlen(src);
    if (n == 0 || n > max_len || n >= cap) return false;
    strcpy(dst, src);
    return true;
}

bool fail(char* err, size_t err_len, const char* msg) {
    snprintf(err, err_len, "%s", msg);
    return false;
}

// Carácter hex a su valor 0-15, o -1 si no es hex. Para security.key.
int hexNibble(char ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    return -1;
}

bool failf(char* err, size_t err_len, const char* fmt, const char* a) {
    snprintf(err, err_len, fmt, a);
    return false;
}

// Variante de dos cadenas. La usa el rechazo por schema, que necesita nombrar
// la versión recibida y las que el firmware acepta: ese texto viaja en el
// CONFIG_RESULT y es lo que se lee en el visor, así que con una sola no basta.
bool failf2(char* err, size_t err_len, const char* fmt,
            const char* a, const char* b) {
    snprintf(err, err_len, fmt, a, b);
    return false;
}

// function string a código Modbus. Devuelve 0 si no es de lectura.
uint8_t readFunctionCode(const char* s) {
    if (strcmp(s, "read_holding_registers") == 0) return 0x03;
    if (strcmp(s, "read_input_registers") == 0) return 0x04;
    if (strcmp(s, "read_coils") == 0) return 0x01;
    if (strcmp(s, "read_discrete_inputs") == 0) return 0x02;
    return 0;
}

uint8_t writeFunctionCode(const char* s) {
    if (strcmp(s, "write_single_coil") == 0) return 0x05;
    if (strcmp(s, "write_single_register") == 0) return 0x06;
    if (strcmp(s, "write_multiple_coils") == 0) return 0x0F;
    if (strcmp(s, "write_multiple_registers") == 0) return 0x10;
    return 0;
}

bool parseValType(const char* s, ValType& out) {
    if (strcmp(s, "uint16") == 0)  { out = ValType::U16; return true; }
    if (strcmp(s, "int16") == 0)   { out = ValType::I16; return true; }
    if (strcmp(s, "uint32") == 0)  { out = ValType::U32; return true; }
    if (strcmp(s, "int32") == 0)   { out = ValType::I32; return true; }
    if (strcmp(s, "float32") == 0) { out = ValType::F32; return true; }
    return false;
}

bool parseByteOrder(const char* s, ByteOrder& out) {
    if (strcmp(s, "ABCD") == 0) { out = ByteOrder::ABCD; return true; }
    if (strcmp(s, "BADC") == 0) { out = ByteOrder::BADC; return true; }
    if (strcmp(s, "CDAB") == 0) { out = ByteOrder::CDAB; return true; }
    if (strcmp(s, "DCBA") == 0) { out = ByteOrder::DCBA; return true; }
    return false;
}

// Parsea una entrada de reads[] o writes[] (comparten campos).
// is_read gobierna qué funciones son válidas (§7 regla 10).
bool parseEntry(JsonObjectConst j, bool is_read,
                char* id, char* name, char* unit,
                uint8_t& function, uint16_t& address,
                uint8_t& count, ValType& type, ByteOrder& order,
                float& scale, float& offset,
                char* err, size_t err_len) {
    if (!copyStr(id, 9, textField(j["id"]), 8) ||
        (!is_read && (!id[1] || id[strspn(id, "abcdefghijklmnopqrstuvwxyz0123456789_")]))) {
        return fail(err, err_len, is_read ? "read id missing or invalid (1-8 bytes)"
                                          : "write id missing or invalid (2-8 characters, a-z, 0-9, _)");
    }
    // name obligatorio (§5.3/§5.4), unit opcional. Se retienen porque se
    // anuncian al gateway en el registro del nodo (frame-format.md §13.2).
    if (!copyStr(name, 33, textField(j["name"]), 32)) {
        return failf(err, err_len, "name missing or invalid in '%s'", id);
    }
    const char* label = textField(j["unit"], "");
    if (!unitlabel::valid(label)) {
        return failf(err, err_len, "unit must be valid UTF-8 text of at most 8 bytes in '%s'", id);
    }
    std::strcpy(unit, label);
    const char* fn = textField(j["function"]);
    if (!fn) return failf(err, err_len, "function missing or invalid in '%s'", id);
    function = is_read ? readFunctionCode(fn) : writeFunctionCode(fn);
    if (function == 0) {
        return failf(err, err_len, "function invalid or incompatible with role in '%s'", id);
    }

    if (!j["address"].is<int>()) {
        return failf(err, err_len, "address missing in '%s'", id);
    }
    const long addr = j["address"].as<long>();
    if (addr < 0 || addr > 0xFFFF) {
        return failf(err, err_len, "address out of range in '%s'", id);
    }
    const JsonVariantConst quantity = j["count"];
    if (!quantity.isUnbound() && !quantity.is<int>()) {
        return failf(err, err_len, is_read ? "read count must be an integer in '%s'"
                                           : "write count must be an integer in '%s'", id);
    }
    const int requested_count = quantity | 1;
    if (requested_count < 1 || requested_count > 125) {
        return failf(err, err_len, is_read ? "read count out of range in '%s'"
                                           : "write count out of range in '%s'", id);
    }
    if (static_cast<uint32_t>(addr) + requested_count > 0x10000UL) {
        return failf(err, err_len, "address range exceeds 65535 in '%s'", id);
    }

    const bool is_register_fn =
        function == 0x03 || function == 0x04 || function == 0x06 || function == 0x10;

    order = ByteOrder::NONE;
    if (is_register_fn) {
        const char* ts = textField(j["type"]);
        if (ts == nullptr || !parseValType(ts, type)) {
            return failf(err, err_len, "type missing or invalid in '%s' (rule 11)", id);
        }
        const uint8_t regs = typeRegisters(type);
        if (regs > 1) {
            const char* bo = textField(j["byte_order"]);
            if (bo == nullptr || !parseByteOrder(bo, order)) {
                return failf(err, err_len,
                             "byte_order required for multi-register type in '%s' (rule 15)", id);
            }
        } else if (!j["byte_order"].isNull()) {
            return failf(err, err_len,
                         "byte_order not allowed for int16/uint16 in '%s' (rule 15)", id);
        }
        if (requested_count != regs) {
            return failf(err, err_len,
                         "count does not match type size in '%s' (rule 12)", id);
        }
    } else {
        // Coils / discrete inputs: sin type ni byte_order (§5.6).
        if (!j["type"].isNull() || !j["byte_order"].isNull()) {
            return failf(err, err_len,
                         "type/byte_order do not apply to coils in '%s' (rule 11)", id);
        }
        if (is_read && requested_count != 1) {
            return failf(err, err_len, "bit read count must be one in '%s'", id);
        }
        type = ValType::U16;
    }

    address = static_cast<uint16_t>(addr);
    count = static_cast<uint8_t>(requested_count);
    if ((!j["scale"].isUnbound() && !j["scale"].is<float>()) ||
        (!j["offset"].isUnbound() && !j["offset"].is<float>())) {
        return failf(err, err_len, "invalid scale or offset in '%s'", id);
    }
    scale  = j["scale"] | 1.0f;
    offset = j["offset"] | 0.0f;
    if (!isfinite(scale) || !isfinite(offset)) return failf(err, err_len, "nonfinite conversion in '%s'", id);
    return true;
}

}  // namespace

uint8_t typeRegisters(ValType t) {
    switch (t) {
        case ValType::U16:
        case ValType::I16: return 1;
        case ValType::U32:
        case ValType::I32:
        case ValType::F32: return 2;
    }
    return 1;
}

const char* valTypeName(ValType t) {
    switch (t) {
        case ValType::U16: return "uint16";
        case ValType::I16: return "int16";
        case ValType::U32: return "uint32";
        case ValType::I32: return "int32";
        case ValType::F32: return "float32";
    }
    return "?";
}

bool isSchemaSupported(const char* schema) {
    if (schema == nullptr || *schema == '\0') return false;
    const size_t n = strlen(schema);
    // Recorre la lista separada por comas comparando elemento a elemento, en
    // vez de buscar la subcadena: "3.1" está dentro de "13.1x" y una búsqueda
    // ingenua daría por bueno un schema inventado.
    for (const char* p = kSupportedSchemas; *p != '\0'; ) {
        const char* comma = strchr(p, ',');
        const size_t len = (comma != nullptr) ? static_cast<size_t>(comma - p)
                                             : strlen(p);
        if (len == n && strncmp(p, schema, n) == 0) return true;
        if (comma == nullptr) break;
        p = comma + 1;
    }
    return false;
}

// Solo se asocia una escritura si cada valor tiene una lectura inequívoca.
static void associateReads(const DeviceDef& d, WriteDef& w, bool bits) {
    const uint8_t count = bits ? w.count : 1;
    if (count > d.n_reads) return;
    for (uint8_t i = 0; i < count; ++i) {
        uint8_t match = d.n_reads;
        for (uint8_t r = 0; r < d.n_reads; ++r) {
            const auto& rd = d.reads[r];
            if (rd.address != w.address + i) continue;
            const bool compatible = bits
                ? rd.function == 0x01 && rd.count == 1 && rd.scale == 1 && rd.offset == 0
                : rd.function == 0x03 && rd.count == w.count && rd.type == w.type &&
                  rd.order == w.order && rd.scale == w.scale && rd.offset == w.offset;
            if (!compatible) continue;
            if (match != d.n_reads) return;
            match = r;
        }
        if (match == d.n_reads) return;
        w.read_indices[i] = match;
    }
    w.n_reads = count;
}

bool load(const char* json_text, Config& c, char* err, size_t err_len) {
    if (json_text == nullptr || json_text[0] == '\0') {
        return fail(err, err_len, "configuration is empty");
    }
    JsonDocument doc;  // ArduinoJson 7 (heap; solo vive durante el parse)
    const DeserializationError derr = deserializeJson(doc, json_text);
    if (derr) {
        return failf(err, err_len, "malformed JSON: %s", derr.c_str());
    }

    // ----- schema_version (regla 1) -----
    // La lista vive en config.h y es la misma que el nodo anuncia en su
    // identidad y en el catálogo del registro, para que quien envía un config
    // pueda comprobarlo antes de gastar el aire.
    //
    // El contrato vigente del proyecto es único antes de la publicación.
    const char* schema = textField(doc["schema_version"]);
    if (!isSchemaSupported(schema)) {
        // El mensaje dice las dos versiones porque viaja en el CONFIG_RESULT
        // y es lo que el operador va a leer en el visor: sin ellas, "no
        // soportado" obliga a ir a buscar qué firmware tiene el nodo.
        return failf2(err, err_len,
                      "schema_version '%s' unsupported; accepted versions: %s",
                      (schema && *schema != '\0') ? schema : "(missing)",
                      kSupportedSchemas);
    }

    // ----- node (reglas 2 y 3) -----
    JsonObjectConst node = doc["node"];
    if (node.isNull()) return fail(err, err_len, "node block missing");
    const JsonVariantConst startup_delay = node["serial_startup_delay_s"];
    if (!startup_delay.isUnbound() &&
        (!startup_delay.is<int>() || !serial_startup::validSeconds(startup_delay.as<int>()))) {
        return fail(err, err_len, "node.serial_startup_delay_s must be an integer from 0 to 20");
    }
    c.serial_startup_delay_s = startup_delay | serial_startup::kDefaultSeconds;
    const int nid = node["id"] | 0;
    if (nid < 1 || nid > 254) return fail(err, err_len, "node.id out of range 1-254 (rule 2)");
    c.node_id = static_cast<uint8_t>(nid);
    const char* deployment = textField(node["deployment_id"], "");
    if (!deployment) return fail(err, err_len, "node.deployment_id invalid");
    if (*deployment) {
        if (strlen(deployment)!=12 || !strcmp(deployment,"000000000000")) return fail(err,err_len,"node.deployment_id invalid");
        for (size_t i=0;i<12;++i) if (!((deployment[i]>='0'&&deployment[i]<='9') ||
            (deployment[i]>='a'&&deployment[i]<='f'))) return fail(err,err_len,"node.deployment_id invalid");
    }
    copyStr(c.deployment_id,sizeof(c.deployment_id),deployment,12);
    const char* ntype = textField(node["type"]);
    if (!ntype) return fail(err, err_len, "node.type invalid (rule 3)");
    if (strcmp(ntype, "node") == 0) {
        c.super_node = false;
    } else if (strcmp(ntype, "super_node") == 0) {
        c.super_node = true;
    } else {
        return fail(err, err_len, "node.type invalid (rule 3)");
    }
    if (!copyStr(c.node_name, sizeof(c.node_name), textField(node["name"], "(unnamed)"), 32))
        return fail(err, err_len, "node.name invalid");

    // La clase C es el valor predeterminado para escucha continua.
    // La clase A se selecciona explícitamente para limitar la bajada.
    const char* nclass = textField(node["class"], "C");
    if (!nclass) return fail(err, err_len, "node.class invalid (expected A or C)");
    if (strcmp(nclass, "C") == 0 || strcmp(nclass, "c") == 0) {
        c.node_class = 'C';
    } else if (strcmp(nclass, "A") == 0 || strcmp(nclass, "a") == 0) {
        c.node_class = 'A';
    } else {
        return failf(err, err_len, "node.class invalid: '%s' (expected A or C)", nclass);
    }

    // ----- transport.lora -----
    JsonObjectConst lora = doc["transport"]["lora"];
    if (lora.isNull()) return fail(err, err_len, "transport.lora block missing");
    if (!copyStr(c.region, sizeof(c.region), textField(lora["region"]), 7)) {
        return fail(err, err_len, "lora.region missing");
    }
    c.freq_hz = lora["frequency_hz"] | uint32_t(0);
    c.sf = lora["sf"] | uint8_t(0);
    if (c.sf < 7 || c.sf > 12) return fail(err, err_len, "lora.sf out of range 7-12");
    c.bw_khz = lora["bw_khz"] | uint16_t(0);
    if (c.bw_khz != 125 && c.bw_khz != 250 && c.bw_khz != 500) {
        return fail(err, err_len, "lora.bw_khz invalid");
    }
    if (!lora_region::containsChannel(c.region, c.freq_hz, c.bw_khz)) {
        return fail(err, err_len, "lora.frequency_hz or bandwidth outside selected region");
    }
    c.tx_dbm = lora["tx_power_dbm"] | uint8_t(0);
    if (c.tx_dbm < 2 || c.tx_dbm > 22) return fail(err, err_len, "lora.tx_power_dbm out of range 2-22");
    const int netid = lora["network_id"] | 0;
    if (netid < 1 || netid > 254) return fail(err, err_len, "lora.network_id out of range 1-254 (rule 7)");
    c.network_id = static_cast<uint8_t>(netid);
    c.send_interval_ms = lora["send_interval_ms"] | uint32_t(0);
    if (c.send_interval_ms < 100) return fail(err, err_len, "lora.send_interval_ms < 100");
    if (!lora["ack_enabled"].is<bool>() || !lora["ack_timeout_ms"].is<uint32_t>() ||
        !lora["max_retries"].is<int>()) {
        return fail(err, err_len, "lora.ack_enabled/ack_timeout_ms/max_retries missing or invalid (rule 14)");
    }
    c.ack_enabled    = lora["ack_enabled"].as<bool>();
    c.ack_timeout_ms = lora["ack_timeout_ms"].as<uint32_t>();
    if (c.ack_timeout_ms < 100) return fail(err, err_len, "lora.ack_timeout_ms < 100");
    const int mr = lora["max_retries"].as<int>();
    if (mr < 0 || mr > 10) return fail(err, err_len, "lora.max_retries out of range 0-10");
    c.max_retries = static_cast<uint8_t>(mr);

    if (!lora["max_ttl"].is<int>() || lora["max_ttl"].as<int>() < 1 || lora["max_ttl"].as<int>() > 15) {
        return fail(err, err_len, "lora.max_ttl required in range 1-15");
    }
    if (!doc["transport"]["mesh"]["max_ttl"].isUnbound()) {
        return fail(err, err_len, "max_ttl belongs to transport.lora");
    }
    c.max_ttl = lora["max_ttl"].as<uint8_t>();

    // ----- transport.lora.security (v2.2, opcional; regla 15) -----
    // Bloque ausente o enabled=false: interfaz en claro (idéntico a v2.1).
    // Con enabled=true, key es obligatoria: exactamente 32 caracteres hex
    // (128 bits). Una key malformada detiene el arranque como cualquier
    // otra violación del schema.
    c.security_enabled = false;
    JsonObjectConst sec = lora["security"];
    if ((!lora["security"].isUnbound() && sec.isNull()) ||
        (!sec["enabled"].isUnbound() && !sec["enabled"].is<bool>()))
        return fail(err, err_len, "lora.security must be an object with optional boolean enabled");
    if (!sec.isNull() && (sec["enabled"] | false)) {
        const char* key = textField(sec["key"]);
        if (key == nullptr || strlen(key) != 32) {
            return fail(err, err_len,
                        "security.key missing or not 32 hex characters (rule 15)");
        }
        for (size_t i = 0; i < 16; ++i) {
            const int hi = hexNibble(key[2 * i]);
            const int lo = hexNibble(key[2 * i + 1]);
            if (hi < 0 || lo < 0) {
                return fail(err, err_len,
                            "security.key contains non-hexadecimal characters (rule 15)");
            }
            c.security_key[i] = static_cast<uint8_t>((hi << 4) | lo);
        }
        c.security_enabled = true;
    }

    // ----- transport.mesh (regla 6) -----
    JsonObjectConst mesh = doc["transport"]["mesh"];
    if (mesh.isNull()) return fail(err, err_len, "transport.mesh block missing (rule 6)");
    if (!mesh["relay_enabled"].is<bool>() ||
        !mesh["beacon_timeout_ms"].is<uint32_t>() || !mesh["parent_min_rssi"].is<int16_t>() ||
        !mesh["parent_hysteresis_db"].is<uint8_t>() || !mesh["parent_missed_frames"].is<uint8_t>() ||
        !mesh["sn_offer_wait_ms"].is<uint32_t>() ||
        (!mesh["gateway_wait_ms"].isUnbound() && !mesh["gateway_wait_ms"].is<uint32_t>())) {
        return fail(err, err_len, "transport.mesh missing or invalid field (rule 6)");
    }
    c.relay_enabled        = mesh["relay_enabled"].as<bool>();

    c.beacon_timeout_ms    = mesh["beacon_timeout_ms"].as<uint32_t>();
    if (c.beacon_timeout_ms < 10000) return fail(err, err_len, "mesh.beacon_timeout_ms < 10000");
    c.parent_min_rssi      = mesh["parent_min_rssi"].as<int16_t>();
    if (c.parent_min_rssi < -120 || c.parent_min_rssi > 0) {
        return fail(err, err_len, "mesh.parent_min_rssi out of range -120..0");
    }
    c.parent_hysteresis_db = mesh["parent_hysteresis_db"].as<uint8_t>();
    c.parent_missed_frames = mesh["parent_missed_frames"].as<uint8_t>();
    if (c.parent_missed_frames < 1) return fail(err, err_len, "mesh.parent_missed_frames < 1");
    c.sn_offer_wait_ms     = mesh["sn_offer_wait_ms"].as<uint32_t>();
    if (c.sn_offer_wait_ms < 200) return fail(err, err_len, "mesh.sn_offer_wait_ms < 200");
    // gateway_wait_ms (v2.3, opcional; default 90000). Tiempo sin registro
    // tras el cual el nodo arranca en modo autónomo (super_node) o busca
    // hora en un supernodo (nodo normal).
    c.gateway_wait_ms      = mesh["gateway_wait_ms"] | 90000UL;
    if (c.gateway_wait_ms < 1000) return fail(err, err_len, "mesh.gateway_wait_ms < 1000");

    // ----- transport.nbiot (reglas 4 y 5) -----
    JsonObjectConst nb = doc["transport"]["nbiot"];
    if (c.super_node && nb.isNull()) {
        return fail(err, err_len, "super_node requires nbiot block (rule 5)");
    }
    if (!c.super_node && !doc["transport"]["nbiot"].isUnbound()) {
        return fail(err, err_len, "node must not include nbiot block (rule 4)");
    }
    JsonObjectConst mqtt = doc["transport"]["mqtt"];
    if (c.super_node && mqtt.isNull()) return fail(err, err_len, "super_node requires mqtt block");
    if (!c.super_node && !doc["transport"]["mqtt"].isUnbound()) return fail(err, err_len, "node must not include mqtt block");
    if (!nb.isNull() && (!nb["mqtt_broker"].isUnbound() || !nb["mqtt_port"].isUnbound()
                         || !nb["tls"].isUnbound() || !nb["mqtt_user"].isUnbound() || !nb["mqtt_pass"].isUnbound()))
        return fail(err, err_len, "MQTT parameters belong to transport.mqtt");
    if (c.super_node) {
        if (!copyStr(c.apn, sizeof(c.apn), textField(nb["apn"]), 32)) {
            return fail(err, err_len, "nbiot.apn missing");
        }
        const char* user = textField(nb["apn_user"], "");
        const char* pass = textField(nb["apn_pass"], "");
        if (!user || !pass || strlen(user) >= sizeof(c.apn_user) || strlen(pass) >= sizeof(c.apn_pass))
            return fail(err, err_len, "invalid nbiot.apn_user or apn_pass");
        strcpy(c.apn_user, user);
        strcpy(c.apn_pass, pass);
        if (!copyStr(c.broker, sizeof(c.broker), textField(mqtt["host"]), 48)) {
            return fail(err, err_len, "mqtt.host missing");
        }
        const int port = mqtt["port"] | 0;
        if (port < 1 || port > 65535) return fail(err, err_len, "mqtt.port invalid");
        c.port = static_cast<uint16_t>(port);
        if (!mqtt["tls"].is<bool>() || !mqtt["tls"].as<bool>()) return fail(err, err_len, "mqtt.tls must be true");
        const char* auth = textField(mqtt["authentication"]);
        if (!auth || strcmp(auth, "client_certificate") != 0
            || !mqtt["user"].isUnbound() || !mqtt["password"].isUnbound())
            return fail(err, err_len, "mqtt requires client_certificate without shared credentials");
        c.tls = true;
        if (!nb["relay_enabled"].is<bool>() || !nb["relay_queue_max"].is<uint16_t>() ||
            !nb["relay_queue_max"].as<uint16_t>() || nb["relay_queue_max"].as<uint16_t>() > kMaxCustodySamples) {
            return fail(err, err_len, "invalid nbiot.relay_enabled or relay_queue_max");
        }
        c.nb_relay_enabled     = nb["relay_enabled"].as<bool>();
        c.relay_queue_max      = nb["relay_queue_max"].as<uint16_t>();
        // Sobre debug del mensaje de telemetría (v3.0, batch-format.md §5).
        if (!nb["debug"].isUnbound() && !nb["debug"].is<bool>())
            return fail(err, err_len, "nbiot.debug must be boolean");
        c.nbiot_debug = nb["debug"] | true;
    }

    // ----- modbus -----
    JsonObjectConst mb = doc["modbus"];
    if (mb.isNull()) return fail(err, err_len, "modbus block missing");
    c.baudrate = mb["baudrate"] | uint32_t(0);
    if (c.baudrate != 2400 && c.baudrate != 4800 && c.baudrate != 9600 &&
        c.baudrate != 19200 && c.baudrate != 38400 && c.baudrate != 57600 &&
        c.baudrate != 115200) {
        return fail(err, err_len, "modbus.baudrate invalid");
    }
    const char* par = textField(mb["parity"]);
    if (!par || (strcmp(par, "N") != 0 && strcmp(par, "E") != 0 && strcmp(par, "O") != 0)) {
        return fail(err, err_len, "modbus.parity invalid");
    }
    c.parity = par[0];
    c.stopbits = mb["stopbits"] | uint8_t(0);
    if (c.stopbits != 1 && c.stopbits != 2) return fail(err, err_len, "modbus.stopbits invalid");
    // Se acepta el modo de diagnóstico del contrato vigente.
    JsonVariantConst dbg = mb["debug"];
    if (dbg.isUnbound()) {
        c.modbus_debug = cfg::ModbusDebug::OFF;
    } else if (dbg.is<const char*>()) {
        const char* s = textField(dbg);
        if (!s) return fail(err, err_len, "modbus.debug invalid");
        if      (strcmp(s, "off")         == 0) c.modbus_debug = cfg::ModbusDebug::OFF;
        else if (strcmp(s, "errors_last") == 0) c.modbus_debug = cfg::ModbusDebug::ERRORS_LAST;
        else if (strcmp(s, "errors_each") == 0) c.modbus_debug = cfg::ModbusDebug::ERRORS_EACH;
        else if (strcmp(s, "all_last")    == 0) c.modbus_debug = cfg::ModbusDebug::ALL_LAST;
        else if (strcmp(s, "all_each")    == 0) c.modbus_debug = cfg::ModbusDebug::ALL_EACH;
        else return fail(err, err_len, "modbus.debug invalid (off/errors_last/errors_each/all_last/all_each)");
    } else {
        return fail(err, err_len, "modbus.debug invalid (expected string)");
    }

    JsonArrayConst devices = mb["devices"];
    if (devices.isNull() || devices.size() == 0) {
        return fail(err, err_len, "modbus.devices empty (minimum 1)");
    }
    if (devices.size() > kMaxDevices) {
        return fail(err, err_len, "too many devices (firmware limit: 4)");
    }

    c.n_devices = 0;
    c.total_reads = 0;
    for (JsonObjectConst jd : devices) {
        DeviceDef& d = c.devices[c.n_devices];
        if (!copyStr(d.name, sizeof(d.name), textField(jd["name"]), 16)) {
            return fail(err, err_len, "device name missing");
        }

        if (!jd["slave_id"].is<int>()) return failf(err, err_len, "device '%s' slave_id must be an integer", d.name);
        const int slave_id = jd["slave_id"].as<int>();
        if (slave_id < 1 || slave_id > 247) return failf(err, err_len, "slave_id out of range 1-247 in '%s'", d.name);
        if (!jd["addressing"].isUnbound()) return fail(err, err_len, "device addressing is not part of the configuration contract");
        d.slave_id = static_cast<uint8_t>(slave_id);
        for (uint8_t i=0;i<c.n_devices;++i) {
            if (c.devices[i].slave_id==d.slave_id) return fail(err,err_len,"duplicate Modbus slave address on the same bus");
        }

        if (!jd["poll_interval_ms"].isUnbound()) return fail(err,err_len,"modbus poll_interval_ms is not part of the configuration contract");

        // read_mode / inter_read_ms (v2.3, ambos opcionales). Ausente =
        // "grouped" con 250 ms, idéntico al comportamiento clásico.
        const char* rm = textField(jd["read_mode"], "grouped");
        if (!rm) return failf(err, err_len, "read_mode must be a string in '%s'", d.name);
        if (strcmp(rm, "grouped") == 0) {
            d.read_mode = ReadMode::GROUPED;
        } else if (strcmp(rm, "individual") == 0) {
            d.read_mode = ReadMode::INDIVIDUAL;
        } else {
            return failf(err, err_len, "read_mode invalid in '%s' (grouped|individual)", d.name);
        }
        if (!jd["inter_read_ms"].isUnbound() && !jd["inter_read_ms"].is<uint32_t>()) {
            return failf(err, err_len, "inter_read_ms must be an unsigned integer in '%s'", d.name);
        }
        d.inter_read_ms = jd["inter_read_ms"] | 250UL;
        if (d.inter_read_ms > 5000) {
            return failf(err, err_len, "inter_read_ms > 5000 in '%s'", d.name);
        }

        JsonArrayConst reads = jd["reads"];
        if (reads.isNull()) return failf(err, err_len, "device '%s' reads array missing", d.name);
        if (reads.size() > kMaxReadsPerDev) {
            return failf(err, err_len, "too many reads in '%s' (firmware limit: 8)", d.name);
        }
        d.n_reads = 0;
        for (JsonObjectConst jr : reads) {
            ReadDef& r = d.reads[d.n_reads];
            if (!parseEntry(jr, /*is_read=*/true, r.id, r.name, r.unit,
                            r.function, r.address,
                            r.count, r.type, r.order, r.scale, r.offset,
                            err, err_len)) {
                return false;
            }
            // v2.3: registros (0x03/0x04) y bits (0x01 coils, 0x02 discrete
            // inputs). El sampler lee cada bit como un valor 0.0/1.0.
            if (r.function != 0x01 && r.function != 0x02 &&
                r.function != 0x03 && r.function != 0x04) {
                return failf(err, err_len,
                             "unsupported read function in '%s' (0x01/0x02/0x03/0x04)",
                             r.id);
            }
            // La serie histórica identifica las lecturas por su ID dentro del nodo.
            for (uint8_t k = 0; k < d.n_reads; ++k) {
                if (strcmp(d.reads[k].id, r.id) == 0) {
                    return failf(err, err_len, "duplicate id '%s' (rule 8)", r.id);
                }
            }
            for (uint8_t previous = 0; previous < c.n_devices; ++previous) {
                const auto& other = c.devices[previous];
                for (uint8_t k = 0; k < other.n_reads; ++k) {
                    if (strcmp(other.reads[k].id, r.id) == 0) {
                        return failf(err, err_len, "duplicate read id '%s' across Modbus devices", r.id);
                    }
                }
            }
            d.n_reads++;
        }

        JsonArrayConst writes = jd["writes"];
        if (!jd["writes"].isUnbound() && writes.isNull())
            return failf(err, err_len, "writes must be an array in '%s'", d.name);
        d.n_writes = 0;
        if (!writes.isNull()) {
            if (writes.size() > kMaxWritesPerDev) {
                return failf(err, err_len, "too many writes in '%s' (firmware limit: 4)", d.name);
            }
            for (JsonObjectConst jw : writes) {
                WriteDef& w = d.writes[d.n_writes];
                if (!parseEntry(jw, /*is_read=*/false, w.id, w.name, w.unit,
                                w.function, w.address,
                                w.count, w.type, w.order, w.scale, w.offset,
                                err, err_len)) {
                    return false;
                }
                if (!w.count || w.count > 125 || uint32_t(w.address)+w.count>65536 ||
                    ((w.function==0x05 || w.function==0x06) && w.count!=1) ||
                    !isfinite(w.scale) || w.scale==0 || !isfinite(w.offset)) {
                    return failf(err, err_len, "invalid write count, address or conversion in '%s'", w.id);
                }
                for (uint8_t k = 0; k < d.n_writes; ++k) {
                    if (strcmp(d.writes[k].id, w.id) == 0) {
                        return failf(err, err_len, "duplicate id '%s' (rule 8)", w.id);
                    }
                }
                // Unicidad también frente a los reads del mismo device.
                for (uint8_t k = 0; k < d.n_reads; ++k) {
                    if (strcmp(d.reads[k].id, w.id) == 0) {
                        return failf(err, err_len, "duplicate id '%s' (rule 8)", w.id);
                    }
                }
                w.n_reads = 0;
                w.ui[0] = 0;
                const bool bits = w.function == 0x05 || w.function == 0x0F;
                JsonObjectConst ui = jw["ui"];
                if (!jw["ui"].isUnbound()) {
                    if (ui.isNull() || measureJson(ui) > 320)
                        return failf(err, err_len, "invalid ui in '%s' (maximum 320 bytes)", w.id);
                    if (!ui["description"].isNull() && !ui["description"].is<const char*>())
                        return failf(err, err_len, "ui description must be a string in '%s'", w.id);
                    const char* kind = ui["kind"] | "number";
                    if (!ui["kind"].isNull() && !ui["kind"].is<const char*>())
                        return failf(err, err_len, "ui kind must be a string in '%s'", w.id);
                    if (strcmp(kind, "number") && strcmp(kind, "select") && strcmp(kind, "action") && strcmp(kind, "switch"))
                        return failf(err, err_len, "invalid ui kind in '%s'", w.id);
                    if (bits && !ui["kind"].isNull() && strcmp(kind, "switch"))
                        return failf(err, err_len, "coil ui must be switch in '%s'", w.id);
                    if (!bits && !strcmp(kind, "switch"))
                        return failf(err, err_len, "switch ui requires coils in '%s'", w.id);
                    for (const char* key : {"min", "max", "step", "value"}) {
                        if (!ui[key].isNull() && (!ui[key].is<double>() || !isfinite(ui[key].as<double>())))
                            return failf(err, err_len, "non-numeric ui field in '%s'", w.id);
                    }
                    if ((!ui["step"].isNull() && ui["step"].as<double>() <= 0) ||
                        (!ui["min"].isNull() && !ui["max"].isNull() && ui["min"].as<double>() > ui["max"].as<double>()))
                        return failf(err, err_len, "invalid ui range in '%s'", w.id);
                    for (const char* key : {"advanced", "confirm"})
                        if (!ui[key].isNull() && !ui[key].is<bool>())
                            return failf(err, err_len, "ui flag must be boolean in '%s'", w.id);
                    if (!strcmp(kind, "action") && !ui["value"].is<double>())
                        return failf(err, err_len, "action ui requires fixed value in '%s'", w.id);
                    auto representable = [&](double value) {
                        const double raw = (value - double(w.offset)) / double(w.scale);
                        if (!isfinite(raw)) return false;
                        if (w.type == ValType::F32) return isfinite(static_cast<float>(raw));
                        const double low = w.type == ValType::I16 ? -32768.0 : w.type == ValType::I32 ? -2147483648.0 : 0.0;
                        const double high = w.type == ValType::U16 ? 65535.0 : w.type == ValType::I16 ? 32767.0 : w.type == ValType::U32 ? 4294967295.0 : 2147483647.0;
                        return round(raw) >= low && round(raw) <= high && fabs(raw - round(raw)) <= 1e-5;
                    };
                    if (!strcmp(kind, "action") && !representable(ui["value"].as<double>()))
                        return failf(err, err_len, "ui action value cannot be represented in '%s'", w.id);
                    if (!strcmp(kind, "select")) {
                        JsonArrayConst options = ui["options"];
                        if (options.isNull() || options.size() < 1 || options.size() > 8)
                            return failf(err, err_len, "select ui requires 1-8 options in '%s'", w.id);
                        for (JsonObjectConst option : options) {
                            const char* label = option["label"] | "";
                            if (!option["value"].is<double>() || !isfinite(option["value"].as<double>()) || !strlen(label) || strlen(label) > 32)
                                return failf(err, err_len, "invalid ui option in '%s'", w.id);
                            if (!representable(option["value"].as<double>()))
                                return failf(err, err_len, "ui option cannot be represented in '%s'", w.id);
                            uint8_t equal = 0;
                            for (JsonObjectConst other : options) equal += other["value"].as<double>() == option["value"].as<double>();
                            if (equal != 1) return failf(err, err_len, "duplicate ui option in '%s'", w.id);
                        }
                    }
                    if (!ui["labels"].isNull()) {
                        JsonArrayConst labels = ui["labels"];
                        if (!bits || labels.isNull() || labels.size() != w.count)
                            return failf(err, err_len, "ui labels must match coils in '%s'", w.id);
                        for (JsonVariantConst label : labels)
                            if (!label.is<const char*>() || !strlen(label.as<const char*>()) || strlen(label.as<const char*>()) > 32)
                                return failf(err, err_len, "invalid coil label in '%s'", w.id);
                    }
                    if (!ui["read_ids"].isNull()) {
                        JsonArrayConst ids = ui["read_ids"];
                        if (ids.isNull() || ids.size() > kMaxReadsTotal || ids.size() != (bits ? w.count : 1))
                            return failf(err, err_len, "ui read_ids count invalid in '%s'", w.id);
                        for (JsonVariantConst id : ids) {
                            const char* name = id | "";
                            uint8_t r = 0;
                            while (r < d.n_reads && strcmp(name, d.reads[r].id)) ++r;
                            if (r == d.n_reads) return failf(err, err_len, "ui read_id missing in '%s'", w.id);
                            for (uint8_t i = 0; i < w.n_reads; ++i)
                                if (w.read_indices[i] == r) return failf(err, err_len, "duplicate ui read_id in '%s'", w.id);
                            w.read_indices[w.n_reads++] = r;
                        }
                    }
                    serializeJson(ui, w.ui, sizeof(w.ui));
                }
                if (!w.n_reads && strcmp(ui["kind"] | "number", "action"))
                    associateReads(d, w, bits);
                d.n_writes++;
            }
        }

        if (c.total_reads + d.n_reads > kMaxReadsTotal) {
            return fail(err, err_len,
                        "configuration read count exceeds firmware capacity (8)");
        }
        c.total_reads += d.n_reads;
        c.n_devices++;
    }

    strcpy(c.location, "null");
    if (!node["location"].isNull()) {
        JsonObjectConst location = node["location"];
        if (location.isNull()) return fail(err, err_len, "location_invalid");
        for (JsonPairConst pair : location)
            if (strcmp(pair.key().c_str(), "initial") && strcmp(pair.key().c_str(), "source") && strcmp(pair.key().c_str(), "modbus"))
                return fail(err, err_len, "location_invalid");
        JsonObjectConst initial = location["initial"];
        if (initial.isNull() || initial.size() != 2 || !initial["latitude"].is<double>() ||
            !initial["longitude"].is<double>()) return fail(err, err_len, "location_coordinates_invalid");
        const double latitude = initial["latitude"].as<double>(), longitude = initial["longitude"].as<double>();
        if (!isfinite(latitude) || latitude < -90 || latitude > 90 || !isfinite(longitude) || longitude < -180 || longitude > 180)
            return fail(err, err_len, "location_coordinates_invalid");
        const char* source = location["source"] | "";
        if (!strcmp(source, "fixed")) {
            if (!location["modbus"].isUnbound()) return fail(err, err_len, "location_source_invalid");
        } else if (!strcmp(source, "modbus")) {
            JsonObjectConst mapping = location["modbus"];
            if (mapping.isNull() || !mapping["slave_id"].is<int>() || mapping["slave_id"].as<int>() < 1 ||
                mapping["slave_id"].as<int>() > 247 || !mapping["max_age_s"].is<int>() ||
                mapping["max_age_s"].as<int>() < 1 || mapping["max_age_s"].as<int>() > 86400)
                return fail(err, err_len, "location_source_invalid");
            for (JsonPairConst pair : mapping) {
                const char* key = pair.key().c_str();
                if (strcmp(key, "slave_id") && strcmp(key, "max_age_s") && strcmp(key, "latitude_read_id") &&
                    strcmp(key, "longitude_read_id") && strcmp(key, "fix_read_id") && strcmp(key, "valid_fix_values"))
                    return fail(err, err_len, "location_source_invalid");
            }
            const bool has_fix = !mapping["fix_read_id"].isUnbound();
            const bool has_fix_values = !mapping["valid_fix_values"].isUnbound();
            if (has_fix != has_fix_values) return fail(err, err_len, "location_fix_invalid");
            if (has_fix) {
                JsonArrayConst values = mapping["valid_fix_values"];
                if (values.isNull() || !values.size() || values.size() > 8) return fail(err, err_len, "location_fix_invalid");
                for (size_t i = 0; i < values.size(); ++i) {
                    if (!values[i].is<double>() || !isfinite(values[i].as<double>())) return fail(err, err_len, "location_fix_invalid");
                    for (size_t j = 0; j < i; ++j)
                        if (values[i].as<double>() == values[j].as<double>()) return fail(err, err_len, "location_fix_invalid");
                }
            }
            const char* keys[] = {"latitude_read_id", "longitude_read_id", "fix_read_id"};
            const char* ids[3] = {};
            for (unsigned i = 0; i < (has_fix ? 3u : 2u); ++i) {
                ids[i] = mapping[keys[i]] | "";
                const size_t length = strlen(ids[i]);
                if (length < 2 || length > 8) return fail(err, err_len, "location_read_invalid");
                for (size_t j = 0; j < length; ++j)
                    if (!((ids[i][j] >= 'a' && ids[i][j] <= 'z') || (ids[i][j] >= '0' && ids[i][j] <= '9') || ids[i][j] == '_'))
                        return fail(err, err_len, "location_read_invalid");
                for (unsigned j = 0; j < i; ++j)
                    if (!strcmp(ids[i], ids[j])) return fail(err, err_len, "location_read_invalid");
                unsigned matches = 0;
                for (uint8_t d = 0; d < c.n_devices; ++d) for (uint8_t r = 0; r < c.devices[d].n_reads; ++r) {
                    const auto& reading = c.devices[d].reads[r];
                    if (strcmp(reading.id, ids[i])) continue;
                    ++matches;
                    if (c.devices[d].slave_id != mapping["slave_id"].as<int>() ||
                        (reading.function != 3 && reading.function != 4) || !isfinite(reading.scale) ||
                        reading.scale == 0 || !isfinite(reading.offset)) return fail(err, err_len, "location_read_invalid");
                }
                if (matches != 1) return fail(err, err_len, "location_read_invalid");
            }
        } else return fail(err, err_len, "location_source_invalid");
        if (measureJson(location) > 512) return fail(err, err_len, "location_too_large");
        serializeJson(location, c.location, sizeof(c.location));
    }

    size_t catalog_bytes = 1 + 32 + 1 + strlen(c.node_name) + 2 + 1 + strlen(kSupportedSchemas) + 1 + 6
        + 5 + 16 * c.total_reads + 7 + strlen(c.location) + 4;
    for (uint8_t d = 0; d < c.n_devices; ++d) {
        const auto& dev = c.devices[d];
        catalog_bytes += 2 + strlen(dev.name);
        for (uint8_t r = 0; r < dev.n_reads; ++r)
            catalog_bytes += 3 + strlen(dev.reads[r].id) + strlen(dev.reads[r].name) + strlen(dev.reads[r].unit);
        for (uint8_t w = 0; w < dev.n_writes; ++w) {
            const auto& wr = dev.writes[w];
            catalog_bytes += 3 + strlen(wr.id) + strlen(wr.name) + strlen(wr.unit)
                + 17 + strlen(dev.name) + 10 + c.total_reads + strlen(wr.ui);
        }
    }
    if (catalog_bytes > catalogtransport::kMaxBytes) return fail(err, err_len, "operation catalog exceeds 2048 bytes");
    return true;
}

}  // namespace cfg
