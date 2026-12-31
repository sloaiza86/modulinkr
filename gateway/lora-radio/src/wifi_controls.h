#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include "oled_setup.h"

namespace wifi_controls {
constexpr std::size_t kPasswordLength = 15;

inline bool validPassword(const char* value) {
    if (!value || std::strlen(value) != kPasswordLength) return false;
    for (std::size_t index = 0; index < kPasswordLength; ++index) {
        const char c = value[index];
        if (index == 4 || index == 9) {
            if (c != '-') return false;
        } else if (!((c >= 'A' && c <= 'Z' && c != 'I' && c != 'O') || (c >= '2' && c <= '9'))) {
            return false;
        }
    }
    return true;
}

inline bool validIp(const char* value) {
    unsigned groups = 0, digits = 0, number = 0;
    for (const char* cursor = value; ; ++cursor) {
        const char c = *cursor;
        if (c >= '0' && c <= '9') {
            number = number * 10 + static_cast<unsigned>(c - '0');
            if (++digits > 3 || number > 255) return false;
        } else if (c == '.' || c == '\0') {
            if (digits == 0 || ++groups > 4) return false;
            if (c == '\0') return groups == 4;
            digits = number = 0;
        } else return false;
    }
}

inline bool parseStatus(char* line, char (&ssid)[10], char (&address)[oled_setup::kAddressCapacity],
                        char (&password)[16]) {
    char* first = std::strchr(line, '\t');
    if (!first) return false;
    *first++ = '\0';
    char* second = std::strchr(first, '\t');
    if (!second) return false;
    *second++ = '\0';
    if (std::strchr(second, '\t') || std::strlen(line) != 9 || std::strncmp(line, "ML-", 3) != 0) return false;
    for (const char* cursor = line + 3; *cursor; ++cursor) {
        if (!((*cursor >= '0' && *cursor <= '9') || (*cursor >= 'A' && *cursor <= 'F'))) return false;
    }
    if (!oled_setup::validAddress(first) || !validPassword(second)) return false;
    std::strcpy(ssid, line);
    std::strcpy(address, first);
    std::strcpy(password, second);
    return true;
}

class PrgButton {
public:
    bool poll(bool pressed, uint32_t now, bool hotspot) {
        if (!hotspot) armed_ = false;
        if (pressed != raw_) { raw_ = pressed; changed_ = now; }
        if (raw_ == stable_ || static_cast<uint32_t>(now - changed_) < 40) return false;
        stable_ = raw_;
        if (stable_) { armed_ = hotspot; return false; }
        const bool retry = armed_ && hotspot;
        armed_ = false;
        return retry;
    }
private:
    bool raw_ = false;
    bool stable_ = false;
    bool armed_ = false;
    uint32_t changed_ = 0;
};
}
