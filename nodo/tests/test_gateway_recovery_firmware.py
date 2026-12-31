"""Comprueba el intercambio firmado entre el Servidor y el firmware del nodo."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from server.api.gateway_recovery_ticket import RecoveryChallenge, seal, sign_invitation


DRIVER = r'''
#include "gateway_recovery_ticket.h"
#include "recovery_vectors.h"

#include <cassert>
#include <cstring>

#include <mbedtls/ctr_drbg.h>
#include <mbedtls/entropy.h>

namespace {
mbedtls_entropy_context entropy;
mbedtls_ctr_drbg_context randomState;

bool randomBytes(std::uint8_t* output, std::size_t length) {
    return mbedtls_ctr_drbg_random(&randomState, output, length) == 0;
}
}

int main() {
    using namespace replacement::gateway_recovery;
    mbedtls_entropy_init(&entropy);
    mbedtls_ctr_drbg_init(&randomState);
    assert(mbedtls_ctr_drbg_seed(&randomState, mbedtls_entropy_func, &entropy, nullptr, 0) == 0);
    LiveChallenge challenge{};
    std::memcpy(challenge.deploymentUid.data(), "deploy", 6);
    challenge.nodeId = 42;
    std::memcpy(challenge.nodeUid.data(), "device", 6);
    std::memcpy(challenge.previousUid.data(), "before", 6);
    std::memcpy(challenge.replacementUid.data(), "after!", 6);
    challenge.operationId.fill('o');
    challenge.previousGeneration = 2;
    challenge.boot = 19;
    challenge.nonce.fill('n');
    challenge.startedAtMs = 100;

    using replacement::VerifyResult;
    constexpr std::uint32_t issuedAt = 1790000000, expiresAt = issuedAt + 600;
    Invitation verified{};
    const auto verify = [&](const std::array<std::uint8_t, kInvitationBytes>& payload,
                            const replacement::Uid& deployment, std::uint32_t currentGeneration,
                            std::uint32_t nowUtc) {
        return verifyInvitation(payload.data(), payload.size(), signer, deployment, currentGeneration, nowUtc, verified);
    };
    assert(verify(invitation, challenge.deploymentUid, challenge.previousGeneration, issuedAt) == VerifyResult::Valid);
    assert(verified.deploymentUid == challenge.deploymentUid && verified.previousUid == challenge.previousUid
           && verified.replacementUid == challenge.replacementUid && verified.operationId == challenge.operationId
           && verified.generation == 5 && verified.issuedAt == issuedAt && verified.expiresAt == expiresAt);
    auto otherDeployment = challenge.deploymentUid;
    otherDeployment[0] ^= 1;
    assert(verify(invitation, otherDeployment, 2, issuedAt) == VerifyResult::ScopeMismatch);
    assert(verify(invitation, challenge.deploymentUid, 5, issuedAt) == VerifyResult::ScopeMismatch);
    auto alteredInvitation = invitation;
    alteredInvitation.back() ^= 1;
    assert(verify(alteredInvitation, challenge.deploymentUid, 2, issuedAt) == VerifyResult::InvalidSignature);
    assert(verify(invitation, challenge.deploymentUid, 2, issuedAt - 1) == VerifyResult::OutsideValidity);
    assert(verify(invitation, challenge.deploymentUid, 2, expiresAt - 1) == VerifyResult::Valid);
    assert(verify(invitation, challenge.deploymentUid, 2, expiresAt) == VerifyResult::OutsideValidity);

    RadioKey expected{};
    expected.fill('k');
    RadioKey key{};
    std::uint32_t generation = 0;
    const auto apply = [&](const replacement::AuthorityKey& authority, const RecoveryPrivateKey& recipient,
                           const std::array<std::uint8_t, kEnvelopeBytes>& payload, std::uint64_t now) {
        return open(ticket.data(), ticket.size(), payload.data(), payload.size(),
                    authority, challenge, recipient, randomBytes, now, key, generation);
    };
    assert(apply(signer, recipient, envelope, 200) && key == expected && generation == 5);
    assert(!apply(otherSigner, recipient, envelope, 200) && key == RadioKey{} && generation == 0);
    assert(!apply(signer, otherRecipient, envelope, 200) && key == RadioKey{} && generation == 0);
    assert(!apply(signer, recipient, envelope, 99));
    assert(!apply(signer, recipient, envelope, 600100));
    auto tampered = envelope;
    tampered.back() ^= 1;
    assert(!apply(signer, recipient, tampered, 200));
    challenge.boot++;
    assert(!apply(signer, recipient, envelope, 200));
    challenge.boot--;
    challenge.previousGeneration = 5;
    assert(!apply(signer, recipient, envelope, 200));
    challenge.previousGeneration = 2;
    challenge.nonce[0] = 0;
    assert(!apply(signer, recipient, envelope, 200));
    challenge.nonce[0] = 'n';
    challenge.replacementUid[0] = 0;
    assert(!apply(signer, recipient, envelope, 200));
    mbedtls_ctr_drbg_free(&randomState);
    mbedtls_entropy_free(&entropy);
}
'''


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MBEDTLS'), 'mbedTLS nativo de pruebas no configurado')
class GatewayRecoveryFirmwareTests(unittest.TestCase):
    def test_server_ticket_for_another_gateway_is_opened_only_by_its_live_recipient(self):
        authority, other_authority, node, other_node = (ec.generate_private_key(ec.SECP256R1()) for _ in range(4))
        challenge = RecoveryChallenge(b'deploy', 42, b'device', b'before', b'after!', b'o' * 16, 2, 19, b'n' * 16)

        def public(key):
            return key.public_key().public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint)

        def private(key):
            return key.private_numbers().private_value.to_bytes(32, 'big')

        ticket, envelope = seal(authority, public(node), challenge, 5, b'k' * 16)
        invitation = sign_invitation(authority, deployment_uid=challenge.deployment_uid,
                                     previous_uid=challenge.previous_uid, replacement_uid=challenge.replacement_uid,
                                     operation_id=challenge.operation_id, generation=5,
                                     issued_at=1790000000, expires_at=1790000600)
        vectors = {'ticket': ticket, 'envelope': envelope, 'invitation': invitation, 'signer': public(authority),
                   'otherSigner': public(other_authority), 'recipient': private(node),
                   'otherRecipient': private(other_node)}
        with TemporaryDirectory(prefix='modulinkr-recovery-envelope-') as temporary:
            path = Path(temporary)
            (path / 'recovery_vectors.h').write_text('\n'.join(
                f'const std::array<std::uint8_t, {len(value)}> {name}{{{",".join(map(str, value))}}};'
                for name, value in vectors.items()
            ))
            source = path / 'test.cpp'
            source.write_text(DRIVER)
            dependency = Path(os.environ['MODULINKR_TEST_MBEDTLS'])
            src = ROOT / 'nodo/src'
            binary = path / 'test'
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-I', str(dependency / 'include'), '-I', str(src), str(source),
                            str(src / 'replacement_ticket.cpp'), str(src / 'gateway_recovery_envelope.cpp'),
                            '-L', str(dependency / 'library'), '-lmbedcrypto', '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
