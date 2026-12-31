#pragma once

#include <cstddef>
#include <cstdint>

namespace oled_text {

struct Bounds {
    int left = 0;
    int top = 0;
    int width = 0;
};

// Se mide el píxel visible para que los acentos y descendentes respeten el espacio de cada fila.
inline Bounds measure(const uint8_t* font, const char* text, std::size_t length) {
    const unsigned first = font[2], count = font[3];
    const int pages = (font[1] + 7) / 8;
    const auto* data = font + 4 + count * 4;
    int left = 1280, right = -1, top = 64, cursor = 0;
    for (std::size_t i = 0; i < length; ++i) {
        unsigned code = static_cast<uint8_t>(text[i]);
        if ((code == 0xc2 || code == 0xc3) && i + 1 < length) {
            code = ((code & 0x1f) << 6) | (static_cast<uint8_t>(text[++i]) & 0x3f);
        }
        if (code < first || code >= first + count) continue;
        const uint8_t* glyph = font + 4 + 4 * (code - first);
        const auto start = glyph[0] * 256 + glyph[1];
        for (int byte = 0; byte < glyph[2]; ++byte) {
            const auto pixels = data[start + byte];
            if (!pixels) continue;
            const int x = cursor + byte / pages;
            if (x < left) left = x;
            if (x > right) right = x;
            int y = 8 * (byte % pages);
            auto bits = pixels;
            while (!(bits & 1)) { bits >>= 1; ++y; }
            if (y < top) top = y;
        }
        cursor += glyph[3];
    }
    return right < 0 ? Bounds{} : Bounds{left, top, right - left + 1};
}

}  // namespace oled_text
