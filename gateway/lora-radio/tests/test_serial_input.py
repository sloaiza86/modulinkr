"""Comprueba el lector serie de la radio LoRa con un puerto simulado."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'main.cpp'


class SerialInputTests(unittest.TestCase):
    def test_discards_entire_oversized_line_and_recovers_at_next_line(self):
        compiler = shutil.which('clang++') or shutil.which('g++')
        if not compiler:
            self.skipTest('No hay compilador C++ de anfitrión')

        source = SOURCE.read_text()
        state = source[source.index('constexpr size_t kInLineMax'):source.index('IRAM_ATTR void onDio1')]
        start = source.index('void pollInput() {')
        reader = source[start:source.index('void processFrame(', start)]
        harness = r'''
#include <cassert>
#include <cstddef>
#include <string>
#include <vector>

struct TestSerial {
    std::string input;
    std::size_t position = 0;

    bool available() const { return position < input.size(); }
    int read() { return input[position++]; }
} Serial;

std::vector<std::string> received;
int dropped = 0;

void handleInLine(char* line, std::size_t length) {
    received.emplace_back(line, length);
}

namespace diag {
void log(const char*, const char*, const char*, const char*) { ++dropped; }
}
'''
        cases = r'''
int main() {
    const std::string fullLine(kInLineMax - 1, 'x');
    Serial.input = fullLine + '\n';
    pollInput();
    assert(received == std::vector<std::string>{fullLine});

    Serial.input += std::string(kInLineMax * 2, 'y');
    pollInput();
    assert(received.size() == 1);

    Serial.input += "tail\nnext\nlast\n";
    pollInput();
    assert(received.size() == 1);
    pollInput();
    assert(received.size() == 2 && received.back() == "next");
    pollInput();
    assert(received.size() == 3 && received.back() == "last");
    assert(dropped == 1);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            test = Path(directory) / 'test.cpp'
            binary = Path(directory) / 'test'
            test.write_text(harness + state + reader + cases)
            subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            str(test), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
