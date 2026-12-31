"""Comprueba la proyección del archivo y la conservación local de credenciales."""
from pathlib import Path
import subprocess
import tempfile
import unittest

NODE = Path(__file__).resolve().parents[1]
ARDUINO_JSON = NODE / '.pio/libdeps/atom-lite/ArduinoJson/src'


class RemoteConfigTest(unittest.TestCase):
    @unittest.skipUnless((ARDUINO_JSON / 'ArduinoJson.h').is_file(), 'ArduinoJson de PlatformIO no disponible')
    def test_remote_round_trip_keeps_secrets_only_on_the_atom(self):
        source = r'''
#include <cassert>
#include <cstring>
#include "remote_config.h"

int main() {
    const char stored[] = R"({"node":{"id":2},"transport":{"lora":{"security":{"enabled":true,"key":"synthetic-key"}},"nbiot":{"apn":"iot.example","apn_user":"synthetic-user","apn_pass":"synthetic-password"},"mqtt":{"host":"local","password":"old-secret"}}})";
    JsonDocument projected;
    assert(remoteconfig::readPublic(stored, sizeof(stored) - 1, projected));
    assert(!projected["transport"]["lora"]["security"]["key"]);
    assert(!projected["transport"]["nbiot"]["apn_user"]);
    assert(!projected["transport"]["nbiot"]["apn_pass"]);
    assert(!projected["transport"]["mqtt"]["password"]);
    assert(projected["transport"]["lora"]["security"]["enabled"] == true);
    assert(projected["transport"]["nbiot"]["apn"] == "iot.example");

    const uint8_t key[16] = {0x01, 0x23, 0x45};
    projected["node"]["name"] = "Cambio normal";
    projected["transport"]["nbiot"]["apn_user"] = "";
    assert(remoteconfig::restoreForWrite(projected, true, true, key, "user", "pass"));
    assert(projected["transport"]["lora"]["security"]["key"] == "01234500000000000000000000000000");
    assert(projected["transport"]["nbiot"]["apn_user"] == "user");
    assert(projected["transport"]["nbiot"]["apn_pass"] == "pass");
    assert(projected["node"]["name"] == "Cambio normal");
    projected["transport"]["lora"]["security"].remove("key");
    projected["transport"]["nbiot"]["apn_user"] = "new";
    assert(!remoteconfig::restoreForWrite(projected, false, true, key, "user", "pass"));
    assert(remoteconfig::restoreForWrite(projected, true, true, key, "user", "pass"));
    assert(projected["transport"]["nbiot"]["apn_user"] == "new");
    JsonDocument invalid;
    assert(!remoteconfig::readPublic("[]", 2, invalid));
}
'''
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            test = folder / 'test.cpp'
            binary = folder / 'test'
            test.write_text(source)
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-I', str(NODE / 'src'), '-I', str(ARDUINO_JSON), str(test),
                            '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
