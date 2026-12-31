#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace unitlabel {
inline bool valid(const char* text) {
    if (!text) return false;
    const size_t n = std::strlen(text);
    if (n > 8) return false;
    const auto* data = reinterpret_cast<const uint8_t*>(text);
    for (size_t i = 0; i < n;) {
        uint32_t code = data[i++];
        if (code < 0x80) {
            if (code < 0x20 || code == 0x7f) return false;
            continue;
        }
        size_t extra;
        uint32_t minimum;
        if (code >= 0xc2 && code <= 0xdf) { extra = 1; minimum = 0x80; code &= 0x1f; }
        else if (code >= 0xe0 && code <= 0xef) { extra = 2; minimum = 0x800; code &= 0x0f; }
        else if (code >= 0xf0 && code <= 0xf4) { extra = 3; minimum = 0x10000; code &= 7; }
        else return false;
        if (i + extra > n) return false;
        while (extra--) {
            const uint8_t next = data[i++];
            if ((next & 0xc0) != 0x80) return false;
            code = (code << 6) | (next & 0x3f);
        }
        if (code < minimum || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) return false;
    }
    return true;
}
}
