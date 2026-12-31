#pragma once

#include <Arduino.h>
#include <cstddef>
#include <cstdint>
#include <string>

#include "config.h"

namespace mqttreplacement {

using Catalog = size_t (*)(uint8_t*, size_t, const cfg::Config&);

struct Transport {
    HardwareSerial* uart = nullptr;
    int8_t rx = -1;
    int8_t tx = -1;
    uint32_t baudrate = 0;
    Catalog catalog = nullptr;
};

const char* request(const Transport& transport, std::string& request_id, std::string& catalog_tag,
                    std::string& csr);
const char* catalog(const Transport& transport, std::string& binary);
const char* prove(const Transport& transport, bool cutover, const char* json, size_t size,
                  std::string& encoded_signature);
const char* commit(const Transport& transport, const char* json, size_t size, bool& restart);
const char* resumeChallenge(const Transport& transport, std::string& request_id, std::string& catalog_tag,
                            std::string& nonce);
const char* proveResume(const Transport& transport, const char* json, size_t size, std::string& signature);
const char* commitResume(const Transport& transport, const char* json, size_t size, bool& restart);

}  // namespace mqttreplacement
