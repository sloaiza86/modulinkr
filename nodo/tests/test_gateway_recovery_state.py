"""Comprueba la persistencia del relevo con tickets reales y NVS simulada."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_gateway_recovery_key import NVS, ROOT, SOURCE
from test_gateway_recovery_transport import ARDUINO, PREFERENCES


DRIVER = r'''
#include "gateway_recovery_key.h"
#include "gateway_recovery_state.h"
#include "replacement_candidate.h"
#include "vectors.h"

#include <algorithm>
#include <cassert>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include <nvs.h>

namespace {
using namespace gateway_recovery_state;

using StoredBytes = std::vector<std::uint8_t>;
std::map<std::string, StoredBytes> flash;
std::string partition;
StoredBytes uncommitted;
bool fail_write = false, fail_commit = false;
std::uint8_t entropy = 0x28;

bool randomBytes(std::uint8_t* output, std::size_t count) {
    std::fill_n(output, count, entropy);
    return true;
}

template<typename Bytes>
void assign(Bytes& out, const char* text) {
    std::memcpy(out.data(), text, out.size());
}

LiveChallenge challengeFor(const Local& local, const char* next_root, std::uint32_t previous, char operation) {
    LiveChallenge challenge{};
    challenge.deploymentUid = local.identity.deployment;
    challenge.nodeId = local.address;
    challenge.nodeUid = local.identity.atom;
    challenge.previousUid = local.root;
    assign(challenge.replacementUid, next_root);
    challenge.previousGeneration = previous;
    challenge.operationId.fill(operation);
    challenge.boot = local.boot;
    challenge.nonce.fill('n');
    challenge.startedAtMs = 100;
    return challenge;
}
}

int nvs_open(const char* name, unsigned mode, nvs_handle_t* result) {
    assert(!std::strcmp(name, "ml-gw-rebind") || !std::strcmp(name, "ml-gw-recovery"));
    partition = name;
    *result = mode;
    return mode == NVS_READONLY && flash.count(name) == 0 ? ESP_ERR_NVS_NOT_FOUND : ESP_OK;
}
int nvs_get_blob(nvs_handle_t, const char*, void* output, std::size_t* length) {
    const auto found = flash.find(partition);
    if (found == flash.end()) return ESP_ERR_NVS_NOT_FOUND;
    if (*length < found->second.size()) return ESP_ERR_NVS_INVALID_LENGTH;
    *length = found->second.size();
    std::memcpy(output, found->second.data(), *length);
    return ESP_OK;
}
int nvs_set_blob(nvs_handle_t mode, const char*, const void* input, std::size_t length) {
    assert(mode == NVS_READWRITE);
    if (fail_write) return ESP_FAIL;
    const auto* bytes = static_cast<const std::uint8_t*>(input);
    uncommitted.assign(bytes, bytes + length);
    return ESP_OK;
}
int nvs_commit(nvs_handle_t mode) {
    assert(mode == NVS_READWRITE);
    if (fail_commit) return ESP_FAIL;
    flash[partition] = uncommitted;
    return ESP_OK;
}
void nvs_close(nvs_handle_t) { uncommitted.clear(); }
void esp_fill_random(void* output, std::size_t size) {
    std::memset(output, 0xA3, size);
}

int main() {
    Local local;
    assign(local.identity.deployment, "deploy");
    assign(local.identity.atom, "node01");
    assign(local.root, "before");
    local.address = 41;
    local.boot = 19;
    auto other = local;
    assign(other.identity.atom, "node02");
    other.address = 42;
    other.boot = 22;
    State state;
    RadioKey radio, expected, previous;
    expected.fill('k');
    previous.fill('s');
    assert(load(local.identity, state) == Result::Missing && state.phase == Phase::None);

    replacement::Trust trust{};
    trust.deploymentUid = local.identity.deployment;
    trust.authorityKey = authority;
    const auto first = challengeFor(local, "after!", 0, 'a');
    const auto propose = [&](const Local& destination, const LiveChallenge& challenge, std::uint64_t now = 200) {
        return prepare(destination, challenge, firstTicket.data(), firstTicket.size(), firstEnvelope.data(),
                       firstEnvelope.size(), previous, randomBytes, now);
    };
    gateway_recovery_key::PublicKey public_key{};
    assert(gateway_recovery_key::prepare(local.identity.atom, randomBytes, public_key) ==
           gateway_recovery_key::Status::Ready);
    assert(propose(local, first) == Result::Rejected);
    assert(replacement::pinReplacementAuthority(trust));
    assert(propose(other, first) == Result::Rejected);
    auto incorrect = local;
    incorrect.address++;
    assert(propose(incorrect, first) == Result::Rejected);
    incorrect = local;
    incorrect.root[0]++;
    assert(propose(incorrect, first) == Result::Rejected);
    assert(propose(local, first, 600100) == Result::Rejected);
    fail_write = true;
    assert(propose(local, first) == Result::StorageUnavailable);
    assert(load(local.identity, state) == Result::Missing);
    fail_write = false;
    assert(propose(local, first) == Result::Success);
    assert(load(local.identity, state) == Result::Success && state.phase == Phase::Prepared);
    assert(state.active.root == local.root && state.active.generation == 0
           && state.candidate.root == first.replacementUid && state.candidate.generation == 4);
    const auto candidate = state.candidate;
    assert(propose(local, first) == Result::Success);
    assert(readRadioKey(local.identity, candidate, radio) == Result::Rejected && radio == RadioKey{});
    assert(readPreviousRadioKey(local.identity, candidate, radio) == Result::Rejected && radio == RadioKey{});
    assert(load(other.identity, state) == Result::Corrupt && state.phase == Phase::None);
    assert(readRadioKey(other.identity, candidate, radio) == Result::Corrupt && radio == RadioKey{});
    incorrect = local;
    incorrect.identity.deployment[0]++;
    assert(load(incorrect.identity, state) == Result::Corrupt);
    auto swapped_nonce = first;
    swapped_nonce.nonce[0]++;
    assert(confirm(local, swapped_nonce, 201) == Result::Rejected);
    incorrect = local;
    incorrect.boot++;
    assert(confirm(incorrect, first, 201) == Result::Rejected);
    fail_commit = true;
    assert(confirm(local, first, 201) == Result::StorageUnavailable);
    assert(load(local.identity, state) == Result::Success && state.phase == Phase::Prepared);
    fail_commit = false;
    assert(confirm(local, first, 201) == Result::Success);
    assert(confirm(local, first, 201) == Result::Success);
    assert(confirm(incorrect, first, 201) == Result::Rejected);

    const auto saved = flash["ml-gw-rebind"];
    flash["ml-gw-rebind"][40] ^= 1;
    assert(load(local.identity, state) == Result::Corrupt && state.phase == Phase::None);
    assert(propose(local, first) == Result::Corrupt);
    assert(readRadioKey(local.identity, candidate, radio) == Result::Corrupt && radio == RadioKey{});
    flash["ml-gw-rebind"] = saved;

    assert(load(local.identity, state) == Result::Success && state.phase == Phase::PendingActivation);
    assert(state.active.root == local.root && state.candidate.root == first.replacementUid);
    assert(readRadioKey(local.identity, candidate, radio) == Result::Success && radio == expected);
    auto restarted_old = local;
    restarted_old.boot++;
    Uid selected{};
    assert(reconcileBoot(restarted_old, previous, true, selected) == Result::Success && selected == local.root);
    auto retry = challengeFor(restarted_old, "after!", 0, 'a');
    const auto waiting = flash;
    assert(prepare(restarted_old, retry, retryTicket.data(), retryTicket.size(), retryEnvelope.data(),
                   retryEnvelope.size(), previous, randomBytes, 201) == Result::Success);
    assert(load(local.identity, state) == Result::Success && state.phase == Phase::Prepared);
    assert(state.active.root == local.root && state.challenge_boot == restarted_old.boot);
    flash = waiting;
    auto booted = local;
    booted.root = candidate.root;
    assert(markApplied(booted, candidate, expected) == Result::Rejected);
    booted.boot++;
    auto wrong_key = expected;
    wrong_key[0]++;
    assert(markApplied(booted, candidate, wrong_key) == Result::Rejected);
    assert(reconcileBoot(restarted_old, wrong_key, true, selected) == Result::Rejected && selected == Uid{});
    assert(reconcileBoot(restarted_old, expected, false, selected) == Result::Rejected && selected == Uid{});
    fail_commit = true;
    assert(reconcileBoot(restarted_old, expected, true, selected) == Result::StorageUnavailable && selected == Uid{});
    assert(load(local.identity, state) == Result::Success && state.phase == Phase::PendingActivation);
    fail_commit = false;
    assert(reconcileBoot(restarted_old, expected, true, selected) == Result::Success && selected == candidate.root);
    assert(load(local.identity, state) == Result::Success && state.phase == Phase::ReceiptPending);
    assert(state.active.root == booted.root && state.active.generation == 4 && state.applied_boot == booted.boot);
    assert(readRadioKey(local.identity, state.active, radio) == Result::Success && radio == expected);
    assert(readPreviousRadioKey(local.identity, state.active, radio) == Result::Success && radio == previous);
    auto wrong_binding = state.active;
    wrong_binding.operation[0]++;
    assert(readPreviousRadioKey(local.identity, wrong_binding, radio) == Result::Rejected && radio == RadioKey{});
    assert(reconcileBoot(booted, previous, true, selected) == Result::Rejected && selected == Uid{});
    assert(propose(local, first) == Result::Rejected);
    assert(markApplied(booted, candidate, expected) == Result::Success);
    assert(acknowledge(booted, candidate, local.boot) == Result::Rejected);
    assert(acknowledge(booted, candidate, booted.boot) == Result::Success);
    assert(acknowledge(booted, candidate, booted.boot) == Result::Success);
    assert(markApplied(booted, candidate, expected) == Result::Success);
    assert(load(local.identity, state) == Result::Success && state.phase == Phase::Complete);

    const auto second = challengeFor(booted, "final!", 4, 'b');
    auto old_generation = second;
    old_generation.previousGeneration = 0;
    assert(prepare(booted, old_generation, staleTicket.data(), staleTicket.size(), staleEnvelope.data(),
                   staleEnvelope.size(), expected, randomBytes, 201) == Result::Rejected);
    assert(prepare(booted, second, nextTicket.data(), nextTicket.size(), nextEnvelope.data(),
                   nextEnvelope.size(), expected, randomBytes, 201) == Result::Success);
    assert(load(local.identity, state) == Result::Success && state.phase == Phase::Prepared);
    assert(state.active.root == booted.root && state.active.generation == 4 && state.candidate.generation == 7);
    assert(readRadioKey(local.identity, state.active, radio) == Result::Success && radio == expected);
    assert(readPreviousRadioKey(local.identity, state.active, radio) == Result::Rejected && radio == RadioKey{});

    auto first_flash = flash;
    flash.clear();
    entropy++;
    assert(gateway_recovery_key::prepare(other.identity.atom, randomBytes, public_key) ==
           gateway_recovery_key::Status::Ready);
    const auto for_other = challengeFor(other, "after!", 0, 'c');
    assert(prepare(other, for_other, otherTicket.data(), otherTicket.size(), otherEnvelope.data(),
                   otherEnvelope.size(), previous, randomBytes, 201) == Result::Success);
    assert(load(other.identity, state) == Result::Success && state.active.generation == 0);
    assert(load(local.identity, state) == Result::Corrupt);
    flash = first_flash;
    assert(load(local.identity, state) == Result::Success && state.active.generation == 4);
}
'''


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MBEDTLS'), 'mbedTLS nativo de pruebas no configurado')
class GatewayRecoveryStateTests(unittest.TestCase):
    def test_signed_handoff_preserves_root_and_keys_until_activated_after_restart(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from server.api.gateway_recovery_ticket import RecoveryChallenge, seal

        def public_bytes(key):
            return key.public_key().public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint)

        authority = ec.generate_private_key(ec.SECP256R1())
        recipient = ec.derive_private_key(int.from_bytes(b'\x28' * 32, 'big'), ec.SECP256R1())
        other = ec.derive_private_key(int.from_bytes(b'\x29' * 32, 'big'), ec.SECP256R1())
        vectors = {'authority': public_bytes(authority)}
        for label, key, node, uid, previous, next_, op, old_gen, boot, next_gen, radio in (
            ('first', recipient, 41, b'node01', b'before', b'after!', b'a', 0, 19, 4, b'k'),
            ('retry', recipient, 41, b'node01', b'before', b'after!', b'a', 0, 20, 4, b'k'),
            ('stale', recipient, 41, b'node01', b'after!', b'final!', b'b', 0, 20, 7, b'z'),
            ('next', recipient, 41, b'node01', b'after!', b'final!', b'b', 4, 20, 7, b'z'),
            ('other', other, 42, b'node02', b'before', b'after!', b'c', 0, 22, 5, b'r'),
        ):
            challenge = RecoveryChallenge(b'deploy', node, uid, previous, next_, op * 16, old_gen, boot, b'n' * 16)
            vectors[f'{label}Ticket'], vectors[f'{label}Envelope'] = seal(
                authority, public_bytes(key), challenge, next_gen, radio * 16)

        dependency = Path(os.environ['MODULINKR_TEST_MBEDTLS'])
        with TemporaryDirectory(prefix='modulinkr-recovery-state-') as directory:
            path = Path(directory)
            (path / 'vectors.h').write_text('\n'.join(
                f'const std::array<std::uint8_t, {len(value)}> {name}{{{",".join(map(str, value))}}};'
                for name, value in vectors.items()
            ))
            (path / 'Arduino.h').write_text(ARDUINO)
            (path / 'Preferences.h').write_text(PREFERENCES)
            (path / 'nvs.h').write_text(NVS)
            (path / 'bootloader_random.h').write_text(
                'inline void bootloader_random_enable() {}\ninline void bootloader_random_disable() {}\n')
            (path / 'esp_random.h').write_text('#include <cstddef>\nvoid esp_fill_random(void*, std::size_t);\n')
            program = path / 'proof'
            driver = path / 'proof.cpp'
            driver.write_text(DRIVER)
            files = ('gateway_recovery_state.cpp', 'gateway_recovery_key.cpp', 'replacement_ticket.cpp',
                     'gateway_recovery_envelope.cpp', 'replacement_candidate.cpp')
            discard_unused = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-I', directory,
                            '-I', str(SOURCE), '-I', str(dependency / 'include'), str(driver),
                            '-ffunction-sections', discard_unused,
                            *(str(SOURCE / file) for file in files),
                            str(dependency / 'library/libmbedcrypto.a'), '-o', str(program)], check=True)
            subprocess.run([str(program)], check=True)
