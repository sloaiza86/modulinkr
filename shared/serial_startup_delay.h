#pragma once

#include <cstdint>

namespace serial_startup {

constexpr uint8_t kDefaultSeconds = 5;
constexpr uint8_t kMaxSeconds = 20;

constexpr bool validSeconds(int seconds) {
    return seconds >= 0 && seconds <= kMaxSeconds;
}

}  // namespace serial_startup
