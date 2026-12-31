#pragma once

#include <cstdint>
#include <cstring>

namespace lora_region {

inline bool containsChannel(const char* region, unsigned long center_hz, uint16_t bw_khz) {
    if (!region || (bw_khz != 125 && bw_khz != 250 && bw_khz != 500)) return false;
    struct Range {
        const char* name;
        uint32_t low_hz;
        uint32_t high_hz;
    };
    static constexpr Range ranges[] = {
        {"EU868", 863000000UL, 870000000UL},
        {"US915", 902000000UL, 928000000UL},
        {"CN470", 470000000UL, 510000000UL},
        {"AS923", 920000000UL, 925000000UL},
    };
    const uint32_t half_hz = bw_khz * 500UL;
    for (const auto& range : ranges) {
        if (std::strcmp(region, range.name) == 0) {
            return center_hz >= range.low_hz + half_hz && center_hz <= range.high_hz - half_hz;
        }
    }
    return false;
}

}  // namespace lora_region
