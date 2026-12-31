"""Ejercita el driver LoRa real con radio y reloj simulados y AES-CCM nativo."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_tx_ack_timing import ARDUINO, SRC


ARDUINO_RADIO = ARDUINO.replace('struct HardwareSerial {', '''
constexpr int SERIAL_8N1 = 0;
struct { void restart() {} } inline ESP;
struct { void write(const uint8_t*, size_t) {} } inline Serial;
using std::max;
using std::min;
struct HardwareSerial {
 void begin(unsigned long, int, int, int) {}
 void end() {}
 void flush() { flush(false); }
 size_t setRxBufferSize(size_t size) { return size; }
''')

DRIVER = r'''
#include <algorithm>
#include <cassert>
#include <cstring>
#include <string>
#include <vector>
#include "gateway_recovery_radio.h"
#define private public
#include "lora.h"
#undef private

using Status = LoraP2P::Status;
using Rx = LoraP2P::RxFrame;
using Key = std::array<uint8_t, protocol::kKeyBytes>;
using Bytes = std::vector<uint8_t>;
namespace rec = gateway_recovery_radio;

uint32_t clock_ms = 0;
uint32_t millis() { return clock_ms; }
void delay(uint32_t duration) { clock_ms += duration; }
uint32_t esp_random() { return 24; }
namespace nodeclock {
bool synced() { return false; }
uint32_t epochNow() { return 0; }
}
namespace deviceid {
unsigned observations = 0;
bool ready() { return true; }
bool blocked(uint8_t) { return false; }
bool peer(uint8_t, Stamp&) { return false; }
bool observe(uint8_t address, const uint8_t* uid, uint32_t) {
    ++observations;
    return address != protocol::kAddrGateway || uid[0] == 80;
}
bool nextNonce(uint8_t* uid, uint32_t& boot, uint32_t& counter) {
    static uint32_t num = 100;
    auto own = deviceid::own();
    std::memcpy(uid, own.uid, 6);
    boot = own.boot;
    counter = ++num;
    return true;
}
}

void set32(uint8_t* where, uint32_t value) {
    for (unsigned index = 0; index < 4; ++index) where[index] = static_cast<uint8_t>(value >> (index * 8));
}

Bytes payload(rec::Phase phase, size_t body_length) {
    Bytes result(rec::kHeaderBytes + body_length);
    result[0] = rec::kVersion;
    result[1] = static_cast<uint8_t>(phase);
    std::fill_n(result.begin() + 2, rec::kOperationBytes, 33);
    return result;
}

Bytes invitation() {
    auto result = payload(rec::Phase::Invitation, rec::kInvitationBytes);
    auto* body = result.data() + rec::kHeaderBytes;
    body[0] = rec::kVersion;
    std::memset(body + 1, 24, 6);
    std::memset(body + 7, 80, 6);
    std::memset(body + 13, 90, 6);
    std::memset(body + 19, 33, 16);
    set32(body + 35, 2);
    set32(body + 39, 1000);
    set32(body + 43, 1600);
    return result;
}

Bytes challenge() {
    auto result = payload(rec::Phase::Challenge, rec::kChallengeBytes);
    auto* body = result.data() + rec::kHeaderBytes;
    std::memset(body, 80, 6);
    set32(body + 6, 1);
    std::memset(body + 10, 87, 16);
    return result;
}

Bytes ticket(uint8_t node) {
    auto result = payload(rec::Phase::Ticket, rec::kTicketBytes);
    auto* body = result.data() + rec::kHeaderBytes;
    body[0] = rec::kVersion;
    std::memset(body + 1, 24, 6);
    body[7] = node;
    std::memset(body + 8, node, 6);
    std::memset(body + 14, 80, 6);
    std::memset(body + 20, 90, 6);
    std::memset(body + 26, 33, 16);
    set32(body + 42, 1);
    set32(body + 46, 2);
    set32(body + 50, node + 100);
    return result;
}

Bytes wire(const Key& key, const Bytes& body, uint8_t destination, uint8_t hop,
           uint8_t type = rec::kType, uint8_t root_uid = 90, uint8_t sequence = 10) {
    using namespace protocol;
    const uint32_t stamp = 5;
    Bytes bytes(kSecOverhead + body.size());
    bytes[kOffSchema] = kSchemaVersion;
    bytes[kOffNetworkId] = 4;
    bytes[kOffHopSrc] = bytes[kOffOriginId] = kAddrGateway;
    bytes[kOffHopDst] = hop;
    bytes[kOffDestId] = destination;
    bytes[kOffTtl] = 4;
    bytes[kOffSeqLow] = sequence;
    bytes[kOffFrameType] = type;
    bytes[kOffPayloadLen] = static_cast<uint8_t>(body.size());
    bytes[kOffTxCounter] = sequence;
    std::memset(bytes.data() + kOffOriginUid, root_uid, 6);
    std::memset(bytes.data() + kOffTxUid, root_uid, 6);
    std::memset(bytes.data() + kOffDestUid, destination, 6);
    set32(bytes.data() + kOffOriginBoot, 11);
    set32(bytes.data() + kOffTxBoot, 11);
    set32(bytes.data() + kOffSecTs, stamp);
    uint8_t nonce[kNonceBytes], aad[kHeaderBytes + kSecTsBytes];
    LoraP2P::buildNonce(nonce, bytes.data(), stamp);
    LoraP2P::buildAad(aad, bytes.data(), stamp);
    mbedtls_ccm_context cipher;
    mbedtls_ccm_init(&cipher);
    assert(mbedtls_ccm_setkey(&cipher, MBEDTLS_CIPHER_ID_AES, key.data(), key.size() * 8) == 0);
    assert(mbedtls_ccm_encrypt_and_tag(&cipher, body.size(), nonce, sizeof(nonce), aad, sizeof(aad),
                                     body.empty() ? bytes.data() : body.data(), bytes.data() + kOffSecPayload,
                                     bytes.data() + kOffSecPayload + body.size(), kMicBytes) == 0);
    mbedtls_ccm_free(&cipher);
    const auto crc = LoraP2P::crc16(bytes.data(), bytes.size() - 2);
    bytes[bytes.size() - 2] = static_cast<uint8_t>(crc);
    bytes.back() = static_cast<uint8_t>(crc >> 8);
    return bytes;
}

struct Node {
    LoraP2P driver;
    HardwareSerial uart;
    uint8_t id;
    uint32_t boot;

    Node(uint8_t id, const Key& key, uint32_t boot = 0) : id(id), boot(boot ? boot : id + 100) {
        driver.initialized_ = true;
        driver.node_id_ = id;
        driver.network_id_ = 4;
        driver.ttl_ = 4;
        driver.uart_ = &uart;
        driver.setSecurity(true, key.data());
        select();
    }

    void select() {
        auto& self = deviceid::currentStamp();
        std::memset(self.uid, id, 6);
        self.boot = boot;
    }

    std::string accept(const Bytes& bytes) {
        select();
        return driver.handleRawFrame(bytes.data(), bytes.size(), -50, 5);
    }

    Rx read() {
        Rx frame{};
        assert(driver.readGatewayRecoveryFrame(frame));
        return frame;
    }

    Bytes sent() {
        select();
        assert(!uart.writes.empty());
        const auto text = uart.writes.back();
        assert(text.rfind("AT+PSEND=", 0) == 0);
        uart.writes.clear();
        Bytes frame;
        for (size_t index = 9; index + 2 < text.size(); index += 2)
            frame.push_back(static_cast<uint8_t>(std::stoul(text.substr(index, 2), nullptr, 16)));
        driver.handleLine("+EVT:TXP2P DONE");
        return frame;
    }
};

int main() {
    using namespace protocol;
    Key old_key{}, next_key{};
    next_key[0] = 1;
    const auto announce = wire(old_key, invitation(), 0, 0);
    auto request = challenge();
    Node direct(3, old_key);
    assert(direct.accept(wire(next_key, invitation(), 0, 0)) == "invalid_mic");
    assert(direct.accept(wire(old_key, {}, 0, 0, kFrameHeartbeat)) == "identity_rejected");
    const auto observations = deviceid::observations;
    assert(direct.accept(announce) == "gateway_recovery_frame");
    Rx unapproved = direct.read();
    assert(direct.driver.sendGatewayRecoveryChallenge(1, request.data(), request.size()) == Status::INVALID_ARGS);
    assert(direct.driver.forwardGatewayRecoveryFrame(unapproved) == Status::INVALID_ARGS);
    assert(direct.driver.approveGatewayRecoveryInvitation(unapproved, 600000));
    assert(direct.driver.sendGatewayRecoveryChallenge(1, request.data(), request.size()) == Status::OK);
    auto sent = direct.sent();
    assert(sent[kOffOriginId] == 3 && sent[kOffHopSrc] == 3 && sent[kOffDestId] == 255 && sent[kOffHopDst] == 255);
    assert(sent[kOffDestUid] == 90);
    assert(direct.accept(wire(old_key, ticket(3), 3, 3)) == "gateway_recovery_frame");
    assert(direct.read().payload_length == kMaxPayloadSecure);
    assert(direct.accept(wire(old_key, ticket(4), 3, 3)) == "gateway_recovery_rejected");
    assert(direct.accept(wire(old_key, ticket(4), 4, 3)) == "gateway_recovery_rejected");
    assert(deviceid::observations == observations);

    Node relay(2, old_key), child(4, old_key);
    assert(relay.accept(announce) == "gateway_recovery_frame");
    auto admitted = relay.read();
    assert(relay.driver.approveGatewayRecoveryInvitation(admitted, 600000));
    assert(relay.driver.forwardGatewayRecoveryFrame(admitted) == Status::OK);
    sent = relay.sent();
    assert(sent[kOffHopSrc] == 2 && sent[kOffOriginId] == 255 && sent[kOffTtl] == 3);
    assert(relay.driver.forwardGatewayRecoveryFrame(admitted) == Status::OK && relay.uart.writes.empty());
    assert(child.accept(sent) == "gateway_recovery_frame");
    assert(child.driver.approveGatewayRecoveryInvitation(child.read(), 600000));

    assert(relay.driver.retainGatewayRecoveryKey());
    relay.driver.setSecurity(true, next_key.data());
    assert(relay.accept(wire(old_key, {}, 0, 0, kFrameHeartbeat, 80)) == "invalid_mic");
    assert(relay.accept(wire(next_key, {}, 0, 0, kFrameHeartbeat, 80)) == "admitted");
    child.select();
    assert(child.driver.sendGatewayRecoveryChallenge(2, request.data(), request.size()) == Status::OK);
    sent = child.sent();
    assert(sent[kOffHopDst] == 2 && sent[kOffDestUid] == 90);
    assert(relay.accept(sent) == "gateway_recovery_frame");
    assert(relay.accept(wire(old_key, ticket(4), 4, 2)) == "gateway_recovery_rejected");
    auto validated = relay.read();
    assert(relay.driver.forwardGatewayRecoveryFrame(validated) == Status::OK);
    sent = relay.sent();
    assert(sent[kOffHopSrc] == 2 && sent[kOffOriginId] == 4 && sent[kOffHopDst] == 255 && sent[kOffTtl] == 3);

    assert(relay.accept(wire(old_key, ticket(4), 4, 2)) == "gateway_recovery_frame");
    assert(relay.driver.forwardGatewayRecoveryFrame(relay.read()) == Status::OK);
    sent = relay.sent();
    assert(sent.size() == 242 && sent[kOffHopSrc] == 2 && sent[kOffDestId] == 4 && sent[kOffHopDst] == 4);
    assert(child.accept(sent) == "gateway_recovery_frame");
    assert(child.driver.forwardGatewayRecoveryFrame(child.read()) == Status::INVALID_ARGS);

    auto capsule = payload(rec::Phase::Envelope, rec::kEnvelopeBytes);
    capsule[rec::kHeaderBytes] = 4;
    assert(relay.accept(wire(old_key, capsule, 4, 2)) == "gateway_recovery_frame");
    assert(relay.driver.forwardGatewayRecoveryFrame(relay.read()) == Status::OK);
    assert(child.accept(relay.sent()) == "gateway_recovery_frame");
    assert(child.read().payload_length == capsule.size());

    Node restarted(2, next_key, relay.boot + 1);
    rec::Operation operation{};
    operation.fill(33);
    assert(!restarted.driver.restoreGatewayRecoveryKey(old_key.data(), operation, 2, 0));
    assert(restarted.driver.restoreGatewayRecoveryKey(old_key.data(), operation, 2, 590000));
    assert(restarted.accept(wire(old_key, {}, 0, 0, kFrameHeartbeat, 80)) == "invalid_mic");
    assert(restarted.accept(wire(next_key, {}, 0, 0, kFrameHeartbeat, 80)) == "admitted");
    assert(restarted.accept(wire(old_key, capsule, 4, 2)) == "gateway_recovery_rejected");
    auto other = invitation();
    set32(other.data() + rec::kHeaderBytes + 35, 3);
    assert(restarted.accept(wire(old_key, other, 0, 0)) == "gateway_recovery_rejected");
    assert(restarted.accept(announce) == "gateway_recovery_frame");
    auto resumed = restarted.read();
    assert(restarted.driver.forwardGatewayRecoveryFrame(resumed) == Status::INVALID_ARGS);
    assert(restarted.driver.approveGatewayRecoveryInvitation(resumed, 600000));
    assert(restarted.driver.forwardGatewayRecoveryFrame(resumed) == Status::OK);
    const auto new_hop = restarted.sent();
    assert(child.accept(new_hop) == "gateway_recovery_frame");
    const auto renewed_parent = child.read();
    assert(child.driver.approveGatewayRecoveryInvitation(renewed_parent, 600000));
    assert(child.accept(wire(old_key, ticket(4), 4, 2)) == "gateway_recovery_rejected");
    child.select();
    assert(child.driver.sendGatewayRecoveryChallenge(3, request.data(), request.size()) == Status::OK);
    assert(restarted.accept(child.sent()) == "gateway_recovery_frame");
    assert(restarted.driver.forwardGatewayRecoveryFrame(restarted.read()) == Status::OK);
    assert(restarted.sent()[kOffHopDst] == 255);
    assert(restarted.accept(wire(old_key, ticket(4), 4, 2)) == "gateway_recovery_frame");
    assert(restarted.driver.forwardGatewayRecoveryFrame(restarted.read()) == Status::OK);
    assert(child.accept(restarted.sent()) == "gateway_recovery_frame");
    assert(child.read().payload_length == kMaxPayloadSecure);
    clock_ms = 590000;
    restarted.driver.poll();
    assert(!restarted.driver.gateway_recovery_ccm_ready_);
    assert(restarted.accept(announce) == "invalid_mic");
    clock_ms = 600000;
    relay.driver.poll();
    assert(!relay.driver.gateway_recovery_ccm_ready_);
    assert(relay.accept(wire(old_key, capsule, 4, 2)) == "gateway_recovery_disabled");

    Node downstream(7, next_key);
    assert(downstream.driver.restoreGatewayRecoveryKey(old_key.data(), operation, 2, 601000));
    clock_ms = 601000;
    downstream.driver.poll();
    child.driver.poll();
    assert(!downstream.driver.gateway_recovery_ccm_ready_);
    auto renewed_invitation = invitation();
    set32(renewed_invitation.data() + rec::kHeaderBytes + 39, 1600);
    set32(renewed_invitation.data() + rec::kHeaderBytes + 43, 2200);
    assert(restarted.accept(wire(next_key, ticket(4), 4, 2)) == "gateway_recovery_disabled");
    assert(restarted.accept(wire(next_key, renewed_invitation, 2, 2)) == "gateway_recovery_disabled");
    const auto next_announcement = wire(next_key, renewed_invitation, 0, 0);
    assert(restarted.accept(next_announcement) == "gateway_recovery_frame");
    const auto operative = restarted.read();
    assert(operative.gateway_recovery_operational);
    assert(restarted.driver.forwardGatewayRecoveryFrame(operative, true) == Status::INVALID_ARGS);
    assert(!restarted.driver.rearmGatewayRecoveryRelay(next_key.data(), operative, 1000000));
    assert(restarted.driver.rearmGatewayRecoveryRelay(old_key.data(), operative, 1000000));
    assert(restarted.driver.forwardGatewayRecoveryFrame(operative) == Status::INVALID_ARGS);
    assert(restarted.driver.forwardGatewayRecoveryFrame(operative, true) == Status::OK);
    const auto renewed_hop = restarted.sent();
    assert(downstream.accept(renewed_hop) == "gateway_recovery_frame");
    const auto downstream_operative = downstream.read();
    assert(downstream_operative.gateway_recovery_operational);
    assert(downstream.driver.rearmGatewayRecoveryRelay(old_key.data(), downstream_operative, 1000000));
    assert(downstream.driver.forwardGatewayRecoveryFrame(downstream_operative, true) == Status::OK);
    assert(child.accept(downstream.sent()) == "invalid_mic");
    assert(downstream.driver.forwardGatewayRecoveryFrame(downstream_operative, true) == Status::OK);
    assert(downstream.uart.writes.empty());

    assert(restarted.accept(wire(old_key, renewed_invitation, 0, 0)) == "gateway_recovery_frame");
    const auto previous = restarted.read();
    assert(!previous.gateway_recovery_operational);
    assert(restarted.driver.approveGatewayRecoveryInvitation(previous, 1000000));
    assert(restarted.driver.forwardGatewayRecoveryFrame(previous) == Status::OK);
    assert(downstream.accept(restarted.sent()) == "gateway_recovery_frame");
    const auto downstream_previous = downstream.read();
    assert(!downstream_previous.gateway_recovery_operational);
    assert(downstream.driver.approveGatewayRecoveryInvitation(downstream_previous, 1000000));
    assert(downstream.driver.forwardGatewayRecoveryFrame(downstream_previous) == Status::OK);
    assert(child.accept(downstream.sent()) == "gateway_recovery_frame");
    assert(child.driver.approveGatewayRecoveryInvitation(child.read(), 1000000));

    assert(child.driver.sendGatewayRecoveryChallenge(4, request.data(), request.size()) == Status::OK);
    assert(downstream.accept(child.sent()) == "gateway_recovery_frame");
    assert(downstream.driver.forwardGatewayRecoveryFrame(downstream.read()) == Status::OK);
    assert(restarted.accept(downstream.sent()) == "gateway_recovery_frame");
    assert(restarted.driver.forwardGatewayRecoveryFrame(restarted.read()) == Status::OK);
    assert(restarted.sent()[kOffHopDst] == 255);
    assert(restarted.accept(wire(next_key, ticket(4), 4, 2)) == "invalid_mic");

    Node alternate(9, next_key);
    assert(alternate.accept(next_announcement) == "gateway_recovery_frame");
    const auto alternate_operative = alternate.read();
    assert(alternate.driver.rearmGatewayRecoveryRelay(old_key.data(), alternate_operative, 1000000));
    assert(alternate.driver.forwardGatewayRecoveryFrame(alternate_operative, true) == Status::OK);
    assert(restarted.accept(alternate.sent()) == "gateway_recovery_frame");
    assert(restarted.driver.rearmGatewayRecoveryRelay(old_key.data(), restarted.read(), 1000000));
    assert(restarted.driver.gateway_recovery_route_.upstream == 255);

    assert(restarted.accept(wire(old_key, ticket(4), 4, 2)) == "gateway_recovery_frame");
    assert(restarted.driver.forwardGatewayRecoveryFrame(restarted.read()) == Status::OK);
    assert(downstream.accept(restarted.sent()) == "gateway_recovery_frame");
    assert(downstream.driver.forwardGatewayRecoveryFrame(downstream.read()) == Status::OK);
    assert(child.accept(downstream.sent()) == "gateway_recovery_frame");
    assert(child.read().payload_length == kMaxPayloadSecure);
    assert(restarted.accept(wire(old_key, capsule, 4, 2)) == "gateway_recovery_frame");
    assert(restarted.driver.forwardGatewayRecoveryFrame(restarted.read()) == Status::OK);
    assert(downstream.accept(restarted.sent()) == "gateway_recovery_frame");
    assert(downstream.driver.forwardGatewayRecoveryFrame(downstream.read()) == Status::OK);
    assert(child.accept(downstream.sent()) == "gateway_recovery_frame");
    assert(child.read().payload_length == capsule.size());
    assert(restarted.accept(wire(old_key, {}, 0, 0, kFrameHeartbeat, 80)) == "invalid_mic");

    clock_ms = 1000000;
    restarted.driver.poll();
    clock_ms = 0x90000000u;
    auto later = invitation();
    std::fill_n(later.begin() + 2, rec::kOperationBytes, 34);
    auto* later_body = later.data() + rec::kHeaderBytes;
    std::memset(later_body + 7, 90, 6);
    std::memset(later_body + 13, 91, 6);
    std::memset(later_body + 19, 34, 16);
    set32(later_body + 35, 3);
    assert(restarted.accept(wire(next_key, later, 0, 0, rec::kType, 91)) == "gateway_recovery_frame");
    const auto new_operation = restarted.read();
    assert(!restarted.driver.rearmGatewayRecoveryRelay(old_key.data(), new_operation, clock_ms + 50000));
    assert(restarted.driver.approveGatewayRecoveryInvitation(new_operation, clock_ms + 50000));
}
'''


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MBEDTLS'), 'Se requiere mbedTLS nativo')
class GatewayRecoveryLoRaTests(unittest.TestCase):
    def test_direct_and_repeater_paths_with_old_key(self):
        dependency = Path(os.environ['MODULINKR_TEST_MBEDTLS'])
        with TemporaryDirectory(prefix='modulinkr-test-gateway-recovery-lora-') as folder:
            path = Path(folder)
            (path / 'Arduino.h').write_text(ARDUINO_RADIO)
            (path / 'esp_random.h').write_text('#pragma once\n#include <cstdint>\nuint32_t esp_random();\n')
            (path / 'esp_timer.h').write_text('#pragma once\ninline long long esp_timer_get_time() { return 0; }\n')
            (path / 'rak_policy.h').write_text('namespace rakpolicy { inline const char *target = "4.2.0", '
                                            '*floor = "4.0.0", *model = "RAK3172", *approved[] = {"4.2.0"}; }')
            (path / 'driver.cpp').write_text(DRIVER)
            program = path / 'driver'
            discard_unused = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-ffunction-sections',
                            '-I', folder, '-I', str(SRC), '-I', str(dependency / 'include'),
                            '-DMODULINKR_RAK_POLICY_HEADER="rak_policy.h"', str(path / 'driver.cpp'),
                            str(SRC / 'lora.cpp'), str(SRC / 'gateway_recovery_radio.cpp'),
                            str(dependency / 'library/libmbedcrypto.a'), discard_unused, '-o', str(program)], check=True)
            subprocess.run([str(program)], check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
