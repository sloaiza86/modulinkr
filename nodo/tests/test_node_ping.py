"""Comprueba el sondeo y el reenvío con los manejadores C++ del Atom."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_tx_ack_timing import function
from test_write_commands import ARDUINO, SRC


STUB = r'''
#include <cassert>
#include "protocol.h"
namespace diag {template<class... Args> void log(Args...) {}}
bool download_active = false, g_trial_active = false, g_fw_trial_active = false;
bool firmwareDownloadActive() { return download_active; }
namespace nodeclock {bool ready = true; bool synced() { return ready; }}
namespace cfgota {bool pending = false; bool active() { return pending; }}
struct { uint8_t node_id = 2; bool relay_enabled = true; } g_cfg;
struct {
    bool has_route = true;
    uint8_t parentId() { return 1; }
    bool routeFor(uint8_t destination, uint8_t& via) {
        assert(destination == 3);
        via = 4;
        return has_route;
    }
} mesh;
uint16_t g_lora_seq = 0;
unsigned long g_relay_down = 0;
void nextSeq() { ++g_lora_seq; }
struct LoraP2P {
    enum class Status { OK };
    struct RxFrame {
        uint8_t dest_id = 2, ttl = 1, payload_length = 3;
        uint8_t payload[4] = {0xa5, 0x3c, protocol::kProbeConfigRead, 0};
    };
    unsigned responses = 0, forwards = 0;
    uint8_t verdict = 0, reason = 0;
    void sendNodePong(uint16_t seq, uint8_t parent, uint16_t request, uint8_t result, uint8_t cause) {
        assert(seq == ++responses && parent == 1 && request == 0x3ca5);
        verdict = result;
        reason = cause;
    }
    Status forwardFrame(const RxFrame& frame, uint8_t via) {
        assert(frame.dest_id == 3 && via == 4 && frame.payload[0] == 0xa5 &&
               frame.payload[1] == 0x3c && frame.payload[2] == protocol::kProbeConfigRead);
        ++forwards;
        return Status::OK;
    }
} lora;
'''

CASES = r'''
void expectResponse(LoraP2P::RxFrame& frame, uint8_t purpose, uint8_t reason) {
    const auto previous = lora.responses;
    frame.payload[2] = purpose;
    handleNodePing(frame);
    assert(lora.responses == previous + 1 && reason == lora.reason);
    assert(lora.verdict == (reason == protocol::kBusyNone ? protocol::kProbeReady : protocol::kProbeBusy));
}

int main() {
    using namespace protocol;
    LoraP2P::RxFrame frame;
    for (const auto destination : {2, 3}) {
        frame.dest_id = destination;
        for (unsigned length = 0; length <= 255; ++length) {
            if (length == 3) continue;
            frame.payload_length = length;
            handleNodePing(frame);
        }
        frame.payload_length = 3;
        for (unsigned purpose = 0; purpose <= 255; ++purpose) {
            if (purpose >= 1 && purpose <= 3) continue;
            frame.payload[2] = purpose;
            handleNodePing(frame);
        }
        frame.payload[2] = kProbeConfigRead;
    }
    assert(!g_lora_seq && !lora.responses && !lora.forwards);
    frame.dest_id = 2;
    for (const auto purpose : {kProbeConfigWrite, kProbeConfigRead, kProbeFirmware}) {
        expectResponse(frame, purpose, kBusyNone);
        download_active = true;
        expectResponse(frame, purpose, kBusyFirmware);
        download_active = false;
        g_trial_active = true;
        expectResponse(frame, purpose, kBusyTrial);
        g_trial_active = false;
        g_fw_trial_active = true;
        expectResponse(frame, purpose, kBusyTrial);
        g_fw_trial_active = false;
    }
    cfgota::pending = true;
    nodeclock::ready = false;
    expectResponse(frame, kProbeConfigWrite, kBusyConfigPending);
    expectResponse(frame, kProbeConfigRead, kBusyNone);
    expectResponse(frame, kProbeFirmware, kBusyNoClock);
    frame.dest_id = 3;
    frame.payload[2] = kProbeConfigRead;
    const auto local = lora.responses;
    handleNodePing(frame);
    g_cfg.relay_enabled = false;
    handleNodePing(frame);
    g_cfg.relay_enabled = true;
    frame.ttl = 0;
    handleNodePing(frame);
    frame.ttl = 1;
    mesh.has_route = false;
    handleNodePing(frame);
    assert(lora.responses == local && g_lora_seq == local && g_relay_down == 1 && lora.forwards == 1);
}
'''


class NodePingTests(unittest.TestCase):
    def test_exact_request_valid_purposes_busy_states_and_relay(self):
        source = (SRC / 'main.cpp').read_text()
        relay = function(source, 'void relayDownlink(const LoraP2P::RxFrame& f, const char* label)')
        handler = function(source, 'void handleNodePing(const LoraP2P::RxFrame& f)')
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / 'Arduino.h').write_text(ARDUINO)
            fixture = directory / 'ping.cpp'
            executable = directory / 'ping'
            fixture.write_text(STUB + relay + '\n' + handler + CASES)
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-I', str(directory), '-I', str(SRC), str(fixture),
                            '-o', str(executable)], check=True)
            subprocess.run([str(executable)], check=True)
