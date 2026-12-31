"""Comprueba la recepción y el anuncio de rutas LoRa con radio simulada."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from test_write_commands import ARDUINO, SRC


HARNESS = r'''
#include <cassert>
#include "mesh.h"
#include "nodeclock.h"

uint64_t clock_us = 1000000;
Mesh mesh;
namespace diag { template<class... Args> void log(Args...) {} }
struct LoraP2P {
    struct RxFrame {
        uint8_t payload_length = 7, payload[7] = {1, 255, 0};
        uint8_t hop_src = 2, hop_dst = 0, ttl = 6, origin_id = 255, dest_id = 0;
        deviceid::Stamp identity{{1,2,3,4,5,6}, 42, {}};
        uint16_t seq = 23;
        uint32_t sec_ts = 1700000000;
        int16_t rssi = -75;
    };
    unsigned long rxResync() const { return 0; }
} lora;

void handleBeacon(const LoraP2P::RxFrame& frame);

void checkEchoOrder() {
    using Stamp = deviceid::Stamp;
    const Stamp root{{1,2,3,4,5,6}, 174, {}};
    auto restart = root;
    restart.boot++;
    mesh = Mesh{};
    mesh.begin(2, 90000, -100, 6, 3, true);
    auto observe = [&](uint8_t sender, uint16_t seq, uint32_t at, const Stamp& stamp,
                       uint32_t epoch = 0, uint8_t ttl = 6) {
        mesh.onBeacon(sender, sender == 255 ? 0 : 1, sender == 255 ? 0 : 255,
                      -40, seq, ttl, epoch, epoch, at, stamp);
    };
    auto echo = [&](uint16_t expected, uint32_t at, const Stamp& source, uint32_t epoch = 0) {
        uint16_t seq; uint8_t ttl; uint32_t carried, security_time;
        assert(mesh.echoDue(at, seq, ttl, carried, security_time));
        assert(seq == expected && ttl == 5 && carried == epoch && security_time == epoch);
        assert(mesh.echoOrigin().boot == source.boot && !memcmp(mesh.echoOrigin().uid,source.uid,6));
    };
    auto quiet = [&](uint32_t at) {
        uint16_t seq; uint8_t ttl; uint32_t epoch, sec;
        assert(!mesh.echoDue(at, seq, ttl, epoch, sec));
    };
    observe(255, 9, 1000, root);
    echo(9, 1100, root);
    assert(mesh.currentEcho(root.uid,root.boot,9,1200));
    assert(!mesh.currentEcho(root.uid,restart.boot,9,1200));
    assert(!mesh.currentEcho(root.uid,root.boot,10,1200));
    assert(!mesh.currentEcho(root.uid,root.boot,9,91000));
    observe(255, 10, 2000, root);
    assert(!mesh.currentEcho(root.uid,root.boot,9,2001));
    observe(255, 13, 2050, root, 123);
    observe(255, 9, 2070, root);
    echo(13, 2150, root, 123);
    observe(1, 9, 3000, root, 0, 5);
    assert(mesh.neighborCount() == 2 && mesh.parentId() == 255);
    quiet(3500);
    observe(255, 17, 4000, root);
    echo(17, 4100, root);
    observe(1, 9, 5000, root, 0, 3);
    observe(255, 9, 5001, root);
    quiet(5501);

    observe(255, 65535, 6000, restart);
    echo(65535, 6100, restart);
    observe(255, 0, 7000, restart);
    echo(0, 7100, restart);
    observe(255, 65535, 7110, restart);
    observe(255, 100, 8200, root);
    quiet(8600);
    observe(255, 4, 9000, restart);
    observe(255, 4, 9030, restart);
    mesh.consumeEcho(4);
    quiet(9400);
    observe(255, 4, 9500, restart);
    quiet(9900);

    observe(255, 40000, 310000, restart);
    observe(255, 40000, 311000, restart);
    quiet(312000);
    observe(255, 40001, 315000, restart);
    echo(40001, 315100, restart);
    auto reconfigured = root;
    reconfigured.uid[0] = 9;
    reconfigured.boot = 1;
    observe(255, 1, 316000, reconfigured);
    echo(1, 316100, reconfigured);

    mesh = Mesh{};
    mesh.begin(2, 90000, -100, 6, 3, true);
    observe(1, 25, 320000, root);
    observe(255, 26, 320010, root, 1, 1);
    assert(mesh.parentId() == 255);
    quiet(320100);
    observe(255, 26, 320200, root);
    echo(26, 320300, root);

    // La secuencia y la sesión del anuncio pendiente permanecen juntas durante el jitter.
    observe(255, 42, 321000, root);
    observe(255, 1, 321001, restart);
    observe(255, 43, 321010, root);
    echo(1, 321101, restart);
    assert(!mesh.currentEcho(reconfigured.uid,restart.boot,1,321200));
    mesh.onDeliveryFail();mesh.onDeliveryFail();mesh.onDeliveryFail();
    assert(!mesh.currentEcho(restart.uid,restart.boot,1,321201));
    mesh = Mesh{};
    mesh.begin(2, 90000, -100, 6, 3, true);
    observe(255,65535,0xfffffff0,root);
    assert(mesh.currentEcho(root.uid,root.boot,65535,10));
    observe(255,0,30,root);
    assert(!mesh.currentEcho(root.uid,root.boot,65535,35));
    assert(mesh.currentEcho(root.uid,root.boot,0,35));
}

int main() {
    checkEchoOrder();
    mesh = Mesh{};
    constexpr uint32_t epoch = 1700000000;
    LoraP2P::RxFrame beacon;
    memcpy(beacon.payload + 3, &epoch, sizeof(epoch));
    uint16_t seq = 0;
    uint8_t ttl = 0;
    uint32_t echoed_epoch = 0, sec_ts = 0;

    mesh.begin(3, 90000, -100, 6, 3, false);
    handleBeacon(beacon);
    assert(mesh.hasParent() && mesh.parentId() == 2 && mesh.ownHop() == 2);
    assert(nodeclock::synced() && nodeclock::epochNow() == epoch);
    assert(!mesh.echoDue(millis() + 500, seq, ttl, echoed_epoch, sec_ts));
    ++beacon.seq;
    handleBeacon(beacon);
    assert(!mesh.echoDue(millis() + 500, seq, ttl, echoed_epoch, sec_ts));

    mesh = Mesh{};
    mesh.begin(3, 90000, -100, 6, 3, true);
    beacon.ttl = 1;
    handleBeacon(beacon);
    assert(mesh.hasParent());
    assert(!mesh.echoDue(millis() + 500, seq, ttl, echoed_epoch, sec_ts));

    beacon.ttl = 6;
    handleBeacon(beacon);
    assert(!mesh.echoDue(millis() + 99, seq, ttl, echoed_epoch, sec_ts));
    assert(mesh.echoDue(millis() + 100, seq, ttl, echoed_epoch, sec_ts));
    assert(seq == beacon.seq && ttl == 5 && echoed_epoch == epoch && sec_ts == beacon.sec_ts);
    handleBeacon(beacon);
    assert(!mesh.echoDue(millis() + 500, seq, ttl, echoed_epoch, sec_ts));
}
'''


class MeshBeaconTests(unittest.TestCase):
    def test_leaf_keeps_route_and_clock_without_echoing(self):
        source = (SRC / 'main.cpp').read_text()
        start = source.index('void handleBeacon(')
        end = source.index('// WELCOME entrante', start)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Arduino.h').write_text(ARDUINO + '\ninline long random(long low, long) { return low; }\n')
            (root / 'esp_timer.h').write_text(
                '#pragma once\nextern uint64_t clock_us;\n'
                'inline int64_t esp_timer_get_time(){ return clock_us; }\n'
                'using portMUX_TYPE=int;\n#define portMUX_INITIALIZER_UNLOCKED 0\n'
                'inline void portENTER_CRITICAL(int*){} inline void portEXIT_CRITICAL(int*){}\n'
            )
            (root / 'test.cpp').write_text(HARNESS + source[start:end])
            subprocess.run([
                'c++', '-std=c++17', '-I', str(root), '-I', str(SRC),
                str(root / 'test.cpp'), str(SRC / 'mesh.cpp'), str(SRC / 'nodeclock.cpp'),
                '-o', str(root / 'test'),
            ], check=True)
            subprocess.run([str(root / 'test')], check=True)
