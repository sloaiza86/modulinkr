"""Comprueba el primer tramo de setup con el lector JSON real y un reloj simulado."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_write_commands import SRC


ARDUINO = r'''
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
extern uint32_t elapsed_ms;
inline void delay(uint32_t ms) { elapsed_ms += ms; }
'''

BOOT = r'''
#include "config.h"
#include <cassert>
#include <iostream>
#include <string>

uint32_t elapsed_ms = 0;
cfg::Config g_cfg;
bool g_configured = false, g_cfg_missing = false, mounted = true, identity_ready = true;
char g_cfg_err[160] = {};
std::string config;
namespace nodeclock { uint32_t epochNow() { return 0; } }
namespace diag { uint32_t (*epochClock)() = nullptr; }
namespace deviceid { bool begin() { return identity_ready; } }
bool g_replacement_entropy = false;
namespace replacement { bool seedReplacementRandom() { return true; } }
namespace configstore {
    enum class ReplacementState { None };
    ReplacementState replacementState() { return ReplacementState::None; }
    bool begin() { return mounted; }
    char* read(size_t& len) {
        len = config.size();
        return len ? strdup(config.c_str()) : nullptr;
    }
}
namespace mqttidentity { void begin() {} }
namespace statusled { constexpr int white = 1; }
void setLed(int) {}
struct { void begin(bool, bool, bool) {} } M5;
struct { void setRxBufferSize(int) {} void begin(int) {} } Serial;
'''


class SerialStartupDelayTests(unittest.TestCase):
    def test_cellular_startup_runs_before_lora_onboarding_return(self):
        main = (SRC / 'main.cpp').read_text()
        setup = main[main.index('void setup() {'):main.index('void loop() {')]
        radio_start = setup.index('startLora();')
        cellular_start = setup.index('g_led_nb_started = nbsvc.begin(nbcfg);')
        onboarding_guard = setup.index('if (!rak::approved() || rak::busy())')
        self.assertLess(radio_start, cellular_start)
        self.assertLess(cellular_start, onboarding_guard)

    def test_config_and_boot_before_health_and_trials(self):
        main = (SRC / 'main.cpp').read_text()
        setup = main[main.index('void setup() {'):main.index('    // Registro de salud', main.index('void setup() {'))]
        remainder = ' '.join(main[main.index(setup) + len(setup):].split())
        self.assertLess(remainder.index('health::load('), remainder.index('g_trial_start_ms = millis()'))
        self.assertLess(remainder.index('health::load('), remainder.index('g_fw_trial_start = millis()'))
        self.assertLess(remainder.index('g_fw_trial_start = millis()'), remainder.index('fwTrialTick(g_fw_trial_start)'))
        harness = BOOT + setup + r'''
}
int main(int argc, char** argv) {
    assert(argc == 2);
    mounted = std::strcmp(argv[1], "unmounted") != 0;
    identity_ready = std::strcmp(argv[1], "identity_failed") != 0;
    std::getline(std::cin, config);
    setup();
    std::cout << g_configured << ' ' << elapsed_ms << ' ' << g_cfg_err;
}
'''
        example = json.loads((SRC.parent / 'tests/fixtures/sensor.json').read_text())
        example['node'].pop('serial_startup_delay_s', None)
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            (fixture / 'Arduino.h').write_text(ARDUINO)
            source = fixture / 'test.cpp'
            source.write_text(harness)
            binary = fixture / 'test'
            library = SRC.parent / '.pio/libdeps/atom-lite/ArduinoJson/src'
            subprocess.run(['clang++', '-std=c++17', '-Wno-deprecated-declarations',
                            '-I', str(fixture), '-I', str(SRC), '-I', str(library),
                            str(source), str(SRC / 'config.cpp'), '-o', str(binary)], check=True)

            def boot(text, mode='mounted'):
                result = subprocess.run([str(binary), mode], input=text, text=True,
                                        capture_output=True, check=True)
                configured, elapsed, error = result.stdout.split(' ', 2)
                return bool(int(configured)), int(elapsed), error

            self.assertEqual(boot(json.dumps(example)), (True, 5000, ''))
            for seconds in (0, 1, 5, 19, 20):
                with self.subTest(seconds=seconds):
                    example['node']['serial_startup_delay_s'] = seconds
                    self.assertEqual(boot(json.dumps(example)), (True, seconds * 1000, ''))
            for invalid in (-1, 21, 4294967296, 5.0, 0.5, '5', False, None, [], {}):
                with self.subTest(invalid=invalid):
                    example['node']['serial_startup_delay_s'] = invalid
                    configured, elapsed, error = boot(json.dumps(example))
                    self.assertEqual((configured, elapsed), (False, 5000))
                    self.assertIn('node.serial_startup_delay_s', error)
            example['node']['serial_startup_delay_s'] = 20
            self.assertEqual(boot(json.dumps(example), 'identity_failed')[:2], (False, 20000))
            example['transport']['lora']['sf'] = 13
            for text, mode in ((json.dumps(example), 'mounted'), ('{', 'mounted'),
                               ('', 'mounted'), ('', 'unmounted')):
                self.assertEqual(boot(text, mode)[:2], (False, 5000))


if __name__ == '__main__':
    unittest.main()
