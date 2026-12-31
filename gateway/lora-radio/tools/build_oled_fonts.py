"""Convierte Fixed 6×10 y Arimo 1.341 al formato de columnas de ThingPulse para la OLED.

La compilación usa directamente el resultado guardado en src. Se regenera
con Pillow 12.3.0 y FreeType 2.14.3 a partir de estos originales.
https://github.com/olikraus/u8g2/blob/8d8be1800732fecaa37c0dd02774396ae18c4ec8/tools/font/bdf/6x10.bdf
https://github.com/googlefonts/Arimo/blob/4a6255f269916ae7ad3fc2706b0935e7621396b8/fonts/variable/Arimo%5Bwght%5D.ttf
"""

import argparse
import hashlib
import re
from pathlib import Path

from PIL import ImageFont


FIXED_SHA256 = "d61fc0a144077b59599d128f31de5c01a7a8a426cf2456d581ba4421af092e19"
ARIMO_SHA256 = "e43898b143ec826ac8cb4034816458a7047fbe0836558de2a1f8c6223ae3e0ca"
HEADER = """// Mapas de bits generados con tools/build_oled_fonts.py.
// Misc Fixed 6×10, con ajuste del espacio entre caracteres.
// Public domain terminal emulator font.  Share and enjoy.
// Arimo 1.341 para la dirección IPv4, el código y el recuento de nodos.
// Copyright 2020 The Arimo Project Authors (https://github.com/googlefonts/arimo)
// Copyright 2026 The Arimo Project Authors (https://github.com/googlefonts/Arimo)
// SIL Open Font License 1.1. El texto completo se encuentra en ../OFL.txt.
#pragma once

#include "oled_driver_font.h"
"""


def fixed_glyphs(source):
    # Se conserva la fila original de cada píxel, incluidas las tildes y las descendentes.
    glyphs = {}
    for block in source.read_text(encoding="ascii").split("STARTCHAR ")[1:]:
        code = int(re.search(r"^ENCODING (\d+)", block, re.M)[1])
        if not 32 <= code < 256:
            continue
        rows = bytes.fromhex(block.split("BITMAP\n", 1)[1].split("ENDCHAR", 1)[0])
        if len(rows) != 10:
            raise ValueError(f"Unexpected glyph height: U+{code:04X}")
        columns = [sum(1 << y for y, row in enumerate(rows) if row & (0x80 >> x)) for x in range(6)]
        start = next((x for x, column in enumerate(columns) if column), None)
        if start is not None:
            end = max(x for x, column in enumerate(columns) if column) + 1
            pixels = b"".join(column.to_bytes(2, "little") for column in columns[start:end])
            glyphs[code] = (end - start + 1, pixels)
    return glyphs


def arimo_glyph(font, code, height, baseline):
    character = chr(code)
    if 127 <= code < 160:
        return 0, b""
    mask, (left, top) = font.getmask2(character, mode="1", anchor="ls")
    advance = round(font.getlength(character, mode="1"))
    bounds = mask.getbbox()
    if not bounds:
        return advance, b""
    x0, y0, x1, y1 = bounds
    # Cada celda deja al menos una columna libre junto al carácter siguiente.
    advance = max(advance, x1 - x0 + 1)
    x_start = min(max(left + x0, 0), advance - (x1 - x0) - 1)
    pages = (height + 7) // 8
    columns = bytearray(pages * advance)
    for y in range(y0, y1):
        row = baseline + top + y
        if not 0 <= row < height:
            raise ValueError(f"Outside font bounds: U+{code:04X}")
        for x in range(x0, x1):
            if mask[y * mask.size[0] + x]:
                columns[(x_start + x - x0) * pages + row // 8] |= 1 << (row % 8)
    return advance, columns.rstrip(b"\0")


def bitmap(name, size, height, glyphs):
    table = [f"const uint8_t {name}[] PROGMEM = {{", f"    {size}, {height}, 32, 224,"]
    data = bytearray()
    for code in range(32, 256):
        advance, pixels = glyphs[code]
        offset = len(data) if pixels else 0xFFFF
        table.append(f"    0x{offset >> 8:02X}, 0x{offset & 255:02X}, "
                     f"0x{len(pixels):02X}, 0x{advance:02X},  // {code}:")
        data.extend(pixels)
    for start in range(0, len(data), 16):
        table.append("    " + ", ".join(f"0x{v:02X}" for v in data[start:start + 16]) + ",")
    return "\n".join([*table, "};", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixed", type=Path)
    parser.add_argument("arimo", type=Path)
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).resolve().parents[1] / "src/oled_fonts.h")
    args = parser.parse_args()
    if hashlib.sha256(args.fixed.read_bytes()).hexdigest() != FIXED_SHA256:
        parser.error("Expected the original Misc Fixed 6x10 BDF")
    if hashlib.sha256(args.arimo.read_bytes()).hexdigest() != ARIMO_SHA256:
        parser.error("Expected the original Arimo 1.341 variable font")
    fixed = fixed_glyphs(args.fixed)
    arimo = ImageFont.truetype(args.arimo, 16)
    small = {code: fixed.get(code, (2, b"")) for code in range(32, 256)}
    large = {code: arimo_glyph(arimo, code, 21, 17) for code in range(32, 256)}
    args.output.write_text("\n".join([HEADER, bitmap("Fixed_6x10", 6, 10, small),
                                      bitmap("Arimo_16", 16, 21, large)]), encoding="utf-8")


if __name__ == "__main__":
    main()
