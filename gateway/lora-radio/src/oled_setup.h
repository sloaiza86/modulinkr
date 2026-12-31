#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace oled_setup {

inline constexpr std::size_t kAddressCapacity = 270;

inline bool validAddress(const char* address) {
    constexpr char scheme[] = "https://";
    if (std::strncmp(address, scheme, sizeof(scheme) - 1) != 0 ||
        std::strlen(address) >= kAddressCapacity) return false;
    const char* host = address + sizeof(scheme) - 1;
    if (!*host) return false;
    for (const char* cursor = host; *cursor; ++cursor) {
        const char c = *cursor;
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
              c == '.' || c == '-' || c == ':' || c == '[' || c == ']')) return false;
    }
    return true;
}

struct NodeCount {
    unsigned online = 0;
    unsigned total = 0;
    bool available = false;

    bool matches(const NodeCount& other) const {
        return online == other.online && total == other.total && available == other.available;
    }
};

inline bool parseNodeCountValue(const char* text, unsigned& result) {
    const auto length = std::strlen(text);
    if (length == 0 || length > 3) return false;
    result = 0;
    for (const char* cursor = text; *cursor; ++cursor) {
        if (*cursor < '0' || *cursor > '9') return false;
        result = result * 10 + static_cast<unsigned>(*cursor - '0');
        if (result > 254) return false;
    }
    return true;
}

inline bool parseAccess(char* fields, NodeCount& count) {
    count = {};
    if (std::strcmp(fields, "-") == 0) return true;
    char* online = std::strchr(fields, ' ');
    if (!online) return false;
    *online++ = '\0';
    if (!validAddress(fields)) return false;
    if (std::strcmp(online, "-") == 0) return true;
    char* total = std::strchr(online, ' ');
    if (!total) return false;
    *total++ = '\0';
    count.available = parseNodeCountValue(online, count.online) &&
                      parseNodeCountValue(total, count.total) && count.online <= count.total;
    return count.available;
}

struct Status {
    char address[kAddressCapacity];
    char code[9];
    uint32_t duration_ms;
};

inline bool parse(char* fields, Status& status) {
    char* code = std::strchr(fields, ' ');
    if (!code) return false;
    *code++ = '\0';
    if (!validAddress(fields)) return false;
    char* seconds = std::strchr(code, ' ');
    if (!seconds || seconds - code != 8) return false;
    *seconds++ = '\0';
    for (const char* digit = code; *digit; ++digit) {
        if (*digit < '0' || *digit > '9') return false;
    }
    const size_t digits = std::strlen(seconds);
    if (digits == 0 || digits > 3) return false;
    uint32_t remaining = 0;
    for (const char* digit = seconds; *digit; ++digit) {
        if (*digit < '0' || *digit > '9') return false;
        remaining = remaining * 10 + static_cast<uint32_t>(*digit - '0');
    }
    if (remaining == 0 || remaining > 900) return false;
    std::strcpy(status.address, fields);
    std::strcpy(status.code, code);
    status.duration_ms = remaining * 1000;
    return true;
}

}  // namespace oled_setup
