"""Comprueba la custodia NVS y la apertura del ticket con flash simulada."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'nodo/src'

NVS = r'''
#pragma once
#include <cstddef>
using nvs_handle_t = unsigned;
enum { NVS_READONLY, NVS_READWRITE, ESP_OK, ESP_ERR_NVS_NOT_FOUND, ESP_ERR_NVS_INVALID_LENGTH,
       ESP_ERR_NVS_TYPE_MISMATCH, ESP_FAIL };
int nvs_open(const char*, unsigned, nvs_handle_t*);
int nvs_get_blob(nvs_handle_t, const char*, void*, std::size_t*);
int nvs_set_blob(nvs_handle_t, const char*, const void*, std::size_t);
int nvs_commit(nvs_handle_t);
void nvs_close(nvs_handle_t);
'''

HARNESS = r'''
#include "gateway_recovery_key.h"
#include "recovery_vectors.h"

#include <algorithm>
#include <cassert>
#include <cstring>
#include <vector>
#include <nvs.h>

using namespace gateway_recovery_key;
std::vector<std::uint8_t> stored, pending;
bool fail_open = false, fail_commit = false, fail_entropy = false, truncate_readback = false;
int read_error = ESP_OK;
unsigned writes = 0;
unsigned opens = 0;
unsigned last_mode = NVS_READWRITE;

int nvs_open(const char* name, unsigned mode, nvs_handle_t* handle) {
    assert(!std::strcmp(name, "ml-gw-recovery") && (mode == NVS_READWRITE || mode == NVS_READONLY));
    ++opens;
    last_mode = mode;
    *handle = 1;
    return fail_open ? ESP_FAIL : ESP_OK;
}
int nvs_get_blob(nvs_handle_t handle, const char* key, void* bytes, std::size_t* size) {
    assert(handle == 1 && !std::strcmp(key, "device-key-v1"));
    if (read_error != ESP_OK) return read_error;
    if (stored.empty()) return ESP_ERR_NVS_NOT_FOUND;
    if (*size < stored.size()) return ESP_ERR_NVS_INVALID_LENGTH;
    *size = stored.size();
    std::memcpy(bytes, stored.data(), stored.size());
    return ESP_OK;
}
int nvs_set_blob(nvs_handle_t, const char*, const void* bytes, std::size_t size) {
    assert(last_mode == NVS_READWRITE);
    const auto* start = static_cast<const std::uint8_t*>(bytes);
    pending.assign(start, start + size);
    ++writes;
    return ESP_OK;
}
int nvs_commit(nvs_handle_t) {
    if (fail_commit) return ESP_FAIL;
    stored = pending;
    if (truncate_readback) stored.pop_back();
    return ESP_OK;
}
void nvs_close(nvs_handle_t) { pending.clear(); }

bool randomBytes(std::uint8_t* output, std::size_t size) {
    if (fail_entropy) return false;
    std::fill_n(output, size, 0x28);
    return true;
}

void checkTicket(const Uid& uid, const Uid& other) {
    using replacement::gateway_recovery::LiveChallenge;
    using replacement::gateway_recovery::RadioKey;
    LiveChallenge challenge{};
    std::memcpy(challenge.deploymentUid.data(), "deploy", 6);
    challenge.nodeId = 42;
    challenge.nodeUid = uid;
    std::memcpy(challenge.previousUid.data(), "before", 6);
    std::memcpy(challenge.replacementUid.data(), "after!", 6);
    challenge.operationId.fill('o');
    challenge.previousGeneration = 2;
    challenge.boot = 19;
    challenge.nonce.fill('n');
    challenge.startedAtMs = 100;
    RadioKey radio_key{};
    RadioKey expected{};
    expected.fill('k');
    std::uint32_t generation = 0;
    const auto apply = [&](const Uid& local_uid, const LiveChallenge& live,
                           const decltype(envelope)& payload) {
        return gateway_recovery_key::open(local_uid, ticket.data(), ticket.size(), payload.data(),
            payload.size(), authority, live, randomBytes, 200, radio_key, generation);
    };

    const auto rebooted_flash = stored;
    stored.clear();
    assert(!apply(uid, challenge, envelope) && writes == 1);
    stored = rebooted_flash;
    assert(apply(uid, challenge, envelope) && radio_key == expected && generation == 5);
    assert(last_mode == NVS_READONLY && writes == 1);

    auto other_challenge = challenge;
    other_challenge.nodeUid = other;
    const auto before = opens;
    assert(!apply(uid, other_challenge, envelope) && opens == before && writes == 1);
    assert(radio_key == RadioKey{} && generation == 0);
    assert(!apply(other, other_challenge, envelope) && opens == before + 1 && writes == 1);
    assert(!apply({}, challenge, envelope) && opens == before + 1 && writes == 1);

    auto tampered = envelope;
    tampered.back() ^= 1;
    assert(!apply(uid, challenge, tampered) && radio_key == RadioKey{} && generation == 0 && writes == 1);
    stored.back() ^= 1;
    assert(!apply(uid, challenge, envelope) && radio_key == RadioKey{} && generation == 0 && writes == 1);
    stored = rebooted_flash;
}

int main() {
    const Uid uid{1, 2, 3, 4, 5, 6}, other{1, 2, 3, 4, 5, 7};
    PublicKey key, original;
    assert(prepare({}, randomBytes, key) == Status::InvalidIdentity && (key == PublicKey{}) && writes == 0);
    assert(readPublic(uid, randomBytes, key) == Status::StorageUnavailable && (key == PublicKey{}) && writes == 0);
    assert(prepare(uid, randomBytes, key) == Status::Ready && key[0] == 4 && writes == 1);
    original = key;
    const auto valid_record = stored;
    assert(original == recipientPublic);
    assert(prepare(uid, randomBytes, key) == Status::Ready && key == original && writes == 1);
    assert(readPublic(uid, randomBytes, key) == Status::Ready && key == original && writes == 1);
    assert(last_mode == NVS_READONLY);
    assert(readPublic(other, randomBytes, key) == Status::Corrupt && (key == PublicKey{}) && writes == 1);
    checkTicket(uid, other);

    assert(prepare(other, randomBytes, key) == Status::Corrupt && (key == PublicKey{}) && writes == 1);
    stored[38] = 2;
    assert(prepare(uid, randomBytes, key) == Status::Corrupt && (key == PublicKey{}) && writes == 1);
    stored = valid_record;
    stored[65] ^= 1;
    assert(prepare(uid, randomBytes, key) == Status::Corrupt && (key == PublicKey{}) && writes == 1);
    stored = valid_record;
    stored[0] += 1;
    assert(prepare(uid, randomBytes, key) == Status::Corrupt && writes == 1);
    stored = valid_record;
    stored.pop_back();
    assert(prepare(uid, randomBytes, key) == Status::Corrupt && writes == 1);

    stored = valid_record;
    fail_entropy = true;
    assert(prepare(uid, randomBytes, key) == Status::CryptoUnavailable && (key == PublicKey{}) && writes == 1);
    fail_entropy = false;
    fail_open = true;
    assert(prepare(uid, randomBytes, key) == Status::StorageUnavailable && writes == 1);
    fail_open = false;
    read_error = ESP_ERR_NVS_TYPE_MISMATCH;
    assert(prepare(uid, randomBytes, key) == Status::Corrupt && writes == 1);
    read_error = ESP_FAIL;
    assert(prepare(uid, randomBytes, key) == Status::StorageUnavailable && writes == 1);
    read_error = ESP_OK;

    stored.clear();
    fail_commit = true;
    assert(prepare(uid, randomBytes, key) == Status::StorageUnavailable && (key == PublicKey{}));
    assert(stored.empty());
    fail_commit = false;
    truncate_readback = true;
    assert(prepare(uid, randomBytes, key) == Status::StorageUnavailable && (key == PublicKey{}));
    const unsigned before = writes;
    assert(prepare(uid, randomBytes, key) == Status::Corrupt && writes == before);
}
'''


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MBEDTLS'), 'mbedTLS nativo de pruebas no configurado')
class GatewayRecoveryKeyTests(unittest.TestCase):
    def test_persisted_key_opens_only_the_signed_ticket_for_this_atom(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from server.api.gateway_recovery_ticket import RecoveryChallenge, seal

        def public_bytes(key):
            return key.public_key().public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint)

        dependency = Path(os.environ['MODULINKR_TEST_MBEDTLS'])
        authority = ec.generate_private_key(ec.SECP256R1())
        recipient = ec.derive_private_key(int.from_bytes(b'\x28' * 32, 'big'), ec.SECP256R1())
        recipient_public = public_bytes(recipient)
        challenge = RecoveryChallenge(b'deploy', 42, bytes(range(1, 7)), b'before', b'after!', b'o' * 16,
                                      2, 19, b'n' * 16)
        ticket, envelope = seal(authority, recipient_public, challenge, 5, b'k' * 16)
        vectors = {'ticket': ticket, 'envelope': envelope, 'authority': public_bytes(authority),
                   'recipientPublic': recipient_public}
        with tempfile.TemporaryDirectory(prefix='modulinkr-recovery-key-') as directory:
            path = Path(directory)
            (path / 'recovery_vectors.h').write_text('\n'.join(
                f'const std::array<std::uint8_t, {len(value)}> {name}{{{",".join(map(str, value))}}};'
                for name, value in vectors.items()
            ))
            (path / 'nvs.h').write_text(NVS)
            (path / 'test.cpp').write_text(HARNESS)
            binary = path / 'test'
            files = ('gateway_recovery_key.cpp', 'replacement_ticket.cpp', 'gateway_recovery_envelope.cpp')
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-I', directory,
                            '-I', str(SOURCE), '-I', str(dependency / 'include'), str(path / 'test.cpp'),
                            *(str(SOURCE / file) for file in files),
                            str(dependency / 'library/libmbedcrypto.a'), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
