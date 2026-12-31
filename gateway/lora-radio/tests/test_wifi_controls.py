"""Verificación de lógica C++ aislada, sin compilar ni cargar el firmware."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WifiControlsTests(unittest.TestCase):
    def test_parser_and_debounced_prg_on_host(self):
        compiler = shutil.which('clang++') or shutil.which('g++')
        if not compiler:
            self.skipTest('No hay compilador C++ de anfitrión')
        source = r'''
#include "wifi_controls.h"
#include "oled_setup.h"
#include <cassert>
#include <cstring>
int main() {
    char ssid[10], address[oled_setup::kAddressCapacity], password[16];
    char valid[] = "ML-ABCDEF\thttps://10.42.0.1:8443\tABCD-EFGH-JKLMN";
    assert(wifi_controls::parseStatus(valid, ssid, address, password));
    assert(std::strcmp(address, "https://10.42.0.1:8443") == 0);
    assert(wifi_controls::validPassword(password));
    char invalid[] = "ML-ABCDEF\thttp://10.42.0.1\tABCD-EFGH-JKLMN";
    assert(!wifi_controls::parseStatus(invalid, ssid, address, password));
    assert(!wifi_controls::validPassword("ABCD-EFGH-IJKLM"));
    assert(!wifi_controls::validPassword("ABCD-EFGH-0JKLM"));
    assert(!wifi_controls::validPassword("ABCD-EFGH-JKLM"));
    char extra[] = "ML-ABCDEF\thttps://10.42.0.1\tABCD-EFGH-JKLMN\tTX 00";
    assert(!wifi_controls::parseStatus(extra, ssid, address, password));
    oled_setup::Status setup;
    char setup_valid[] = "https://gateway.planta.norte.red.example:9445 01234567 900";
    assert(oled_setup::parse(setup_valid, setup));
    assert(std::strcmp(setup.address, "https://gateway.planta.norte.red.example:9445") == 0);
    assert(std::strcmp(setup.code, "01234567") == 0);
    assert(setup.duration_ms == 900000);
    char setup_expired[] = "https://192.168.1.23 01234567 0";
    assert(!oled_setup::parse(setup_expired, setup));
    char setup_bad_code[] = "https://192.168.1.23 0123456a 900";
    assert(!oled_setup::parse(setup_bad_code, setup));
    char setup_no_ip[] = "0.0.0.0 01234567 900";
    assert(!oled_setup::parse(setup_no_ip, setup));
    char setup_extra[] = "https://192.168.1.23 01234567 1 TX";
    assert(!oled_setup::parse(setup_extra, setup));
    assert(oled_setup::validAddress("https://[2001:db8::1]:9445"));
    assert(!oled_setup::validAddress("https://gateway.local/login"));
    assert(!oled_setup::validAddress("https://user@gateway.local"));
    wifi_controls::PrgButton button;
    assert(!button.poll(false, 0, true));
    assert(!button.poll(true, 100, true));
    assert(!button.poll(false, 110, true));
    assert(!button.poll(true, 120, true));
    assert(!button.poll(true, 160, true));
    assert(!button.poll(false, 180, true));
    assert(!button.poll(false, 210, true));
    assert(button.poll(false, 220, true));
    assert(!button.poll(false, 300, true));
    assert(!button.poll(true, 400, false));
    assert(!button.poll(true, 450, false));
    assert(!button.poll(false, 470, true));
    assert(!button.poll(false, 520, true));
    assert(!button.poll(true, 600, true));
    assert(!button.poll(true, 640, true));
    assert(!button.poll(true, 650, false));
    assert(!button.poll(true, 660, true));
    assert(!button.poll(false, 670, true));
    assert(!button.poll(false, 710, true));
}
'''
        with tempfile.TemporaryDirectory() as directory:
            src, binary = Path(directory)/'test.cpp', Path(directory)/'test'
            src.write_text(source)
            subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT/'src'), str(src), '-o', str(binary)], check=True, capture_output=True)
            subprocess.run([str(binary)], check=True, capture_output=True)

    def test_password_fits_current_oled_font_without_truncation(self):
        font = ROOT/'src/oled_fonts.h'
        data = font.read_text().split('const uint8_t Arimo_16')[0]
        rows = re.findall(r'0x([0-9A-F]+), 0x([0-9A-F]+), 0x([0-9A-F]+), 0x([0-9A-F]+),\s*// (\d+):', data)
        widths = {int(row[4]): int(row[3], 16) for row in rows}
        alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
        widest_password = 13 * max(widths[ord(char)] for char in alphabet) + 2 * widths[ord('-')]
        self.assertEqual(widest_password, 90)
        self.assertLessEqual(2 + widest_password, 128)

    def test_fixed_alphabet_distinct_and_on_baseline(self):
        data = (ROOT / 'src/oled_fonts.h').read_text().split('const uint8_t Arimo_16')[0]
        font = data.split('Fixed_6x10[] PROGMEM = {', 1)[1].split('};', 1)[0]
        bitmap = bytes(int(value, 0) for value in re.sub(r'//.*', '', font).strip().rstrip(',').split(','))
        width, height, first, count = bitmap[:4]
        self.assertEqual((width, height), (6, 10))
        pixels = bitmap[4 + count * 4:]

        def glyph(char):
            offset = 4 + 4 * (ord(char) - first)
            high, low, size, _ = bitmap[offset:offset + 4]
            start = high * 256 + low
            return pixels[start:start + size]

        alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
        self.assertEqual(len({glyph(c) for c in alphabet}), len(alphabet))
        for char in 'AHBrz257':
            columns = glyph(char)
            last_row = max(int.from_bytes(columns[i:i + 2], 'little').bit_length() - 1
                           for i in range(0, len(columns), 2))
            self.assertEqual(last_row, 7, char)


if __name__ == '__main__':
    unittest.main()
