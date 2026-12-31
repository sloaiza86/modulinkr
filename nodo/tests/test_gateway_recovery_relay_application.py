"""Comprueba la selección del contexto de reenvío tras aplicar el relevo."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'src'

HARNESS = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <string_view>
#include <vector>

#include "gateway_recovery_radio.h"
#include "gateway_recovery_state.h"

namespace recovery_radio = gateway_recovery_radio;
namespace recovery_state = gateway_recovery_state;
namespace recovery_ticket = replacement::gateway_recovery;

constexpr recovery_state::Uid kDeployment{1, 2, 3, 4, 5, 6};
constexpr recovery_state::Uid kOldRoot{8, 2, 3, 4, 5, 6};
constexpr recovery_state::Uid kNewRoot{9, 2, 3, 4, 5, 6};
constexpr recovery_state::Uid kNode{7, 2, 3, 4, 5, 6};
constexpr recovery_state::OperationId kOperation{0x21};
constexpr recovery_state::RadioKey kPreviousKey{0x31};
constexpr std::uint32_t kEpoch = 1100;
constexpr std::uint32_t kMillis = 1234;

enum class Call { Authority, Verify, Read, Rearm, Wipe, Approve, Forward, ForwardPrevious, Random, Challenge };
std::vector<Call> calls;
bool clock_synced = true;
bool authority_available = true;
bool previous_key_available = true;
bool rearm_succeeds = true;
replacement::VerifyResult verification = replacement::VerifyResult::Valid;
std::uint32_t verification_generation{};
std::uint32_t verification_utc{};
std::uint32_t rearm_deadline{};
const std::uint8_t* temporary_key{};
recovery_ticket::LiveChallenge sent_challenge;

struct LoraP2P {
    struct RxFrame {
        std::uint8_t payload[recovery_radio::kHeaderBytes + recovery_ticket::kInvitationBytes]{};
        std::uint8_t payload_length = sizeof(payload);
        bool gateway_recovery_operational = true;
    };

    bool approveGatewayRecoveryInvitation(const RxFrame&, std::uint32_t) {
        calls.push_back(Call::Approve);
        return true;
    }

    bool rearmGatewayRecoveryRelay(const std::uint8_t* key, const RxFrame& frame, std::uint32_t deadline) {
        assert(frame.gateway_recovery_operational && key == temporary_key);
        assert(std::equal(kPreviousKey.begin(), kPreviousKey.end(), key));
        calls.push_back(Call::Rearm);
        rearm_deadline = deadline;
        return rearm_succeeds;
    }

    void forwardGatewayRecoveryFrame(const RxFrame&, bool use_previous = false) {
        calls.push_back(use_previous ? Call::ForwardPrevious : Call::Forward);
    }
} lora;

struct { bool relay_enabled = true; } g_cfg;
struct { recovery_ticket::LiveChallenge challenge; } gatewayRecoveryAttempt;

std::uint32_t millis() { return kMillis; }
namespace nodeclock {
bool synced() { return clock_synced; }
std::uint32_t epochNow() { assert(clock_synced); return kEpoch; }
}

namespace replacement {
bool readReplacementAuthority(const Uid& deployment, AuthorityKey& authority) {
    assert(deployment == kDeployment);
    calls.push_back(Call::Authority);
    authority[0] = 4;
    return authority_available;
}

bool replacementRandom(std::uint8_t* output, std::size_t length) {
    calls.push_back(Call::Random);
    std::fill_n(output, length, 0x41);
    return true;
}

namespace gateway_recovery {
VerifyResult verifyInvitation(const std::uint8_t* body, std::size_t size, const AuthorityKey& authority,
                              const Uid& deployment, std::uint32_t minimum, std::uint32_t utc, Invitation& out) {
    assert(size == kInvitationBytes && authority[0] == 4 && deployment == kDeployment);
    calls.push_back(Call::Verify);
    verification_generation = minimum;
    verification_utc = utc;
    if (verification != VerifyResult::Valid) return verification;
    std::copy_n(body + 1, out.deploymentUid.size(), out.deploymentUid.begin());
    if (out.deploymentUid != deployment) return VerifyResult::ScopeMismatch;
    std::copy_n(body + 7, out.previousUid.size(), out.previousUid.begin());
    std::copy_n(body + 13, out.replacementUid.size(), out.replacementUid.begin());
    std::copy_n(body + 19, out.operationId.size(), out.operationId.begin());
    out.generation = recovery_radio::read32(body + 35);
    out.issuedAt = recovery_radio::read32(body + 39);
    out.expiresAt = recovery_radio::read32(body + 43);
    if (out.generation <= minimum) return VerifyResult::ScopeMismatch;
    if (utc && (utc < out.issuedAt || utc >= out.expiresAt)) return VerifyResult::OutsideValidity;
    return VerifyResult::Valid;
}
}
}

namespace gateway_recovery_state {
Result readPreviousRadioKey(const Identity& identity, const Binding& binding, RadioKey& key) {
    assert(identity.deployment == kDeployment && identity.atom == kNode);
    assert(binding.root == kNewRoot && binding.generation == 2 && binding.operation == kOperation);
    calls.push_back(Call::Read);
    if (!previous_key_available) return Result::Missing;
    key = kPreviousKey;
    temporary_key = key.data();
    return Result::Success;
}
}

void mbedtls_platform_zeroize(void* key, std::size_t length) {
    if (temporary_key) {
        assert(key == temporary_key && length == kPreviousKey.size());
        calls.push_back(Call::Wipe);
        temporary_key = nullptr;
    }
    std::memset(key, 0, length);
}

void sendGatewayRecoveryChallenge(const recovery_ticket::LiveChallenge& challenge) {
    calls.push_back(Call::Challenge);
    sent_challenge = challenge;
}

#include "invitation-handler.inc"

void store32(std::uint8_t* out, std::uint32_t value) {
    for (unsigned index = 0; index != 4; ++index) out[index] = static_cast<std::uint8_t>(value >> (index * 8));
}

LoraP2P::RxFrame invitation() {
    LoraP2P::RxFrame frame;
    frame.payload[0] = recovery_radio::kVersion;
    frame.payload[1] = static_cast<std::uint8_t>(recovery_radio::Phase::Invitation);
    std::copy(kOperation.begin(), kOperation.end(), frame.payload + 2);
    auto* body = frame.payload + recovery_radio::kHeaderBytes;
    body[0] = recovery_radio::kVersion;
    std::copy(kDeployment.begin(), kDeployment.end(), body + 1);
    std::copy(kOldRoot.begin(), kOldRoot.end(), body + 7);
    std::copy(kNewRoot.begin(), kNewRoot.end(), body + 13);
    std::copy(kOperation.begin(), kOperation.end(), body + 19);
    store32(body + 35, 2);
    store32(body + 39, 1000);
    store32(body + 43, 1600);
    return frame;
}

bool called(Call value) { return std::find(calls.begin(), calls.end(), value) != calls.end(); }

int main(int argc, char** argv) {
    assert(argc == 2);
    const std::string_view scenario = argv[1];
    auto frame = invitation();
    recovery_state::Local local{{kDeployment, kNode}, kNewRoot, 21, 65};
    recovery_state::State state{recovery_state::Phase::Complete, {kNewRoot, 2, kOperation}};
    if (scenario == "untrusted") verification = replacement::VerifyResult::InvalidSignature;
    if (scenario == "no-anchor") authority_available = false;
    if (scenario == "wrong-deployment") ++frame.payload[recovery_radio::kHeaderBytes + 1];
    if (scenario == "expired") store32(frame.payload + recovery_radio::kHeaderBytes + 43, kEpoch);
    if (scenario == "wrong-operation") {
        ++frame.payload[2];
        ++frame.payload[recovery_radio::kHeaderBytes + 19];
    }
    if (scenario == "wrong-generation") store32(frame.payload + recovery_radio::kHeaderBytes + 35, 3);
    if (scenario == "wrong-root") ++frame.payload[recovery_radio::kHeaderBytes + 13];
    if (scenario == "no-clock" || scenario == "old-context") clock_synced = false;
    if (scenario == "not-relay") g_cfg.relay_enabled = false;
    if (scenario == "no-previous-key") previous_key_available = false;
    if (scenario == "rearm-fails") rearm_succeeds = false;
    if (scenario == "old-context") frame.gateway_recovery_operational = false;
    if (scenario == "pending") {
        state.phase = recovery_state::Phase::Prepared;
        state.active = {kOldRoot, 1, {}};
        local.root = kOldRoot;
    }

    handleGatewayRecoveryInvitation(frame, local, state, kMillis);
    assert(temporary_key == nullptr);
    if (scenario == "success") {
        assert(verification_generation == 1 && verification_utc == kEpoch);
        assert(rearm_deadline == kMillis + 500000);
        assert(called(Call::Wipe) && called(Call::Rearm) && called(Call::ForwardPrevious));
        assert(std::find(calls.begin(), calls.end(), Call::Rearm) < std::find(calls.begin(), calls.end(), Call::ForwardPrevious));
        assert(!called(Call::Approve) && !called(Call::Forward) && !called(Call::Challenge));
    } else if (scenario == "old-context") {
        assert(verification_utc == 0);
        assert((calls == std::vector<Call>{Call::Authority, Call::Verify, Call::Approve, Call::Forward}));
    } else if (scenario == "pending") {
        assert((calls == std::vector<Call>{Call::Authority, Call::Verify, Call::Approve, Call::Forward,
                                           Call::Random, Call::Challenge}));
        assert(sent_challenge.deploymentUid == kDeployment && sent_challenge.nodeUid == kNode);
        assert(sent_challenge.previousUid == kOldRoot && sent_challenge.replacementUid == kNewRoot);
        assert(sent_challenge.operationId == kOperation && sent_challenge.previousGeneration == 1);
        assert(sent_challenge.nodeId == local.address && sent_challenge.boot == local.boot);
    } else {
        assert(!called(Call::Approve) && !called(Call::Forward) && !called(Call::ForwardPrevious) && !called(Call::Challenge));
        if (scenario == "rearm-fails") assert(called(Call::Read) && called(Call::Rearm) && called(Call::Wipe));
        else if (scenario == "no-previous-key") assert(called(Call::Read) && !called(Call::Rearm));
        else assert(!called(Call::Read) && !called(Call::Rearm));
    }
}
'''


class GatewayRecoveryRelayApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = TemporaryDirectory(prefix='modulinkr-recovery-relay-application-')
        cls.addClassCleanup(temporary.cleanup)
        build = Path(temporary.name)
        source = (SOURCE / 'main.cpp').read_text()
        start = source.index('void handleGatewayRecoveryInvitation(')
        end = source.index('\nvoid processGatewayRecoveryRadio()', start)
        (build / 'invitation-handler.inc').write_text(source[start:end])
        harness = build / 'harness.cpp'
        harness.write_text(HARNESS)
        cls.binary = build / 'harness'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-Wall', '-Wextra', '-Werror',
                        '-I', str(SOURCE), str(harness), str(SOURCE / 'gateway_recovery_radio.cpp'),
                        '-o', str(cls.binary)], cwd=build, check=True, timeout=30)

    def test_rearms_only_after_accepting_a_current_signed_invitation(self):
        for scenario in ('success', 'untrusted', 'no-anchor', 'wrong-deployment', 'expired', 'wrong-operation',
                         'wrong-generation', 'wrong-root', 'no-clock', 'not-relay', 'no-previous-key', 'rearm-fails'):
            with self.subTest(scenario=scenario):
                subprocess.run([str(self.binary), scenario], check=True, timeout=5)

    def test_old_context_keeps_existing_forwarding_and_pending_node_can_challenge(self):
        for scenario in ('old-context', 'pending'):
            with self.subTest(scenario=scenario):
                subprocess.run([str(self.binary), scenario], check=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
