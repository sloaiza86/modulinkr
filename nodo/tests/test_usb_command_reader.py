"""Comprueba el encuadre de órdenes USB con un puerto simulado."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'commission.cpp'


class UsbCommandReaderTests(unittest.TestCase):
    def test_limits_and_resynchronization(self):
        compiler = shutil.which('clang++') or shutil.which('g++')
        if not compiler:
            self.skipTest('No hay compilador C++ de anfitrión')

        source = SOURCE.read_text()
        state = source[source.index('char   g_line['):source.index('// Respuesta en UNA escritura')]
        reader = source[source.index('void poll() {'):source.index('}  // namespace commission')]
        harness = r'''
#include <cassert>
#include <cstring>
#include <string>
#include <vector>
void mbedtls_platform_zeroize(void* data, size_t size) { std::memset(data, 0, size); }

struct TestSerial {
    std::string input;
    size_t position = 0;
    bool available() const { return position < input.size(); }
    int read() { return input[position++]; }
} Serial;

std::vector<std::string> received;
void handleLine(const char* line) { received.emplace_back(line); }
'''
        cases = r'''
int main() {
    const std::string atLimit = "CFG." + std::string(sizeof(g_line) - 5, 'x');
    Serial.input = atLimit + "\r\n";
    poll();
    assert(received == std::vector<std::string>{atLimit});

    Serial.input += std::string(sizeof(g_line) * 3, 'y');
    poll();
    assert(g_discard_line);
    assert(received.size() == 1);

    Serial.input += "tail\r";
    poll();
    assert(g_discard_line);
    Serial.input += "\nCFG.TEST\n";
    poll();
    assert(!g_discard_line);
    assert(g_line_len == 0);
    assert(received.size() == 2 && received.back() == "CFG.TEST");
}
'''
        with tempfile.TemporaryDirectory() as directory:
            test = Path(directory) / 'reader.cpp'
            binary = Path(directory) / 'reader'
            test.write_text(harness + state + reader + cases)
            subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            str(test), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
