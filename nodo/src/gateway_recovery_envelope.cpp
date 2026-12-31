#include "gateway_recovery_ticket.h"

#include <algorithm>
#include <cstring>

#include <mbedtls/ecdh.h>
#include <mbedtls/gcm.h>
#include <mbedtls/md.h>
#include <mbedtls/platform_util.h>

namespace replacement {
namespace gateway_recovery {
namespace {

constexpr std::size_t kScopeBytes = 70;
constexpr std::size_t kPublicBytes = 65;
constexpr std::size_t kNonceBytes = 12;
constexpr std::size_t kTagBytes = 16;
constexpr char kDomain[] = "ModuLinkr gateway recovery envelope v1";
constexpr std::size_t kContextBytes = sizeof(kDomain) + kScopeBytes;

bool deriveShared(const RecoveryPrivateKey& recipient, const std::uint8_t* envelope,
                  SecureRandom random, std::uint8_t (&output)[32]) {
    mbedtls_ecp_group group;
    mbedtls_ecp_point point;
    mbedtls_mpi scalar, shared;
    mbedtls_ecp_group_init(&group);
    mbedtls_ecp_point_init(&point);
    mbedtls_mpi_init(&scalar);
    mbedtls_mpi_init(&shared);
    auto fill = [](void* state, unsigned char* bytes, std::size_t length) {
        return (*static_cast<SecureRandom*>(state))(bytes, length) ? 0 : -1;
    };
    const bool ready = envelope[0] == 4 && mbedtls_ecp_group_load(&group, MBEDTLS_ECP_DP_SECP256R1) == 0
        && mbedtls_ecp_point_read_binary(&group, &point, envelope, kPublicBytes) == 0
        && mbedtls_ecp_check_pubkey(&group, &point) == 0
        && mbedtls_mpi_read_binary(&scalar, recipient.data(), recipient.size()) == 0
        && mbedtls_ecp_check_privkey(&group, &scalar) == 0
        && mbedtls_ecdh_compute_shared(&group, &shared, &point, &scalar, fill, &random) == 0
        && mbedtls_mpi_write_binary(&shared, output, sizeof(output)) == 0;
    mbedtls_mpi_free(&shared);
    mbedtls_mpi_free(&scalar);
    mbedtls_ecp_point_free(&point);
    mbedtls_ecp_group_free(&group);
    return ready;
}

bool deriveKey(const mbedtls_md_info_t* algorithm, const LiveChallenge& challenge,
               const std::uint8_t (&shared)[32], const std::uint8_t* context, std::uint8_t (&key)[16]) {
    std::uint8_t extract[32] = {};
    std::uint8_t input[kContextBytes + 1];
    std::uint8_t expand[32] = {};
    std::memcpy(input, context, kContextBytes);
    // HKDF-SHA-256 requiere un solo bloque de expansión para una clave AES-128.
    input[kContextBytes] = 1;
    const bool ready = mbedtls_md_hmac(algorithm, challenge.nonce.data(), challenge.nonce.size(),
                                       shared, sizeof(shared), extract) == 0
        && mbedtls_md_hmac(algorithm, extract, sizeof(extract), input, sizeof(input), expand) == 0;
    if (ready) std::memcpy(key, expand, sizeof(key));
    mbedtls_platform_zeroize(extract, sizeof(extract));
    mbedtls_platform_zeroize(expand, sizeof(expand));
    return ready;
}

}

bool open(const std::uint8_t* ticket, std::size_t ticketLength, const std::uint8_t* envelope,
          std::size_t envelopeLength, const AuthorityKey& authority, const LiveChallenge& challenge,
          const RecoveryPrivateKey& recipient, SecureRandom random, std::uint64_t nowMs,
          RadioKey& radioKey, std::uint32_t& nextGeneration) {
    static_assert(kEnvelopeBytes == kPublicBytes + kNonceBytes + RadioKey{}.size() + kTagBytes,
                  "Unexpected recovery envelope length");
    nextGeneration = 0;
    radioKey.fill(0);
    if (envelope == nullptr || envelopeLength != kEnvelopeBytes || random == nullptr) return false;
    const auto* algorithm = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    ConfigHash digest{};
    std::uint32_t generation = 0;
    if (algorithm == nullptr || mbedtls_md(algorithm, envelope, envelopeLength, digest.data()) != 0
            || verify(ticket, ticketLength, authority, challenge, digest, nowMs, generation) != VerifyResult::Valid) {
        return false;
    }

    std::uint8_t associated[kContextBytes + kPublicBytes];
    std::memcpy(associated, kDomain, sizeof(kDomain));
    std::memcpy(associated + sizeof(kDomain), ticket, kScopeBytes);
    std::memcpy(associated + kContextBytes, envelope, kPublicBytes);
    const auto* nonce = envelope + kPublicBytes;
    const auto* ciphertext = nonce + kNonceBytes;
    const auto* tag = ciphertext + radioKey.size();

    std::uint8_t shared[32] = {};
    std::uint8_t key[16] = {};
    RadioKey plaintext{};
    mbedtls_gcm_context cipher;
    mbedtls_gcm_init(&cipher);
    const bool valid = deriveShared(recipient, envelope, random, shared)
        && deriveKey(algorithm, challenge, shared, associated, key)
        && mbedtls_gcm_setkey(&cipher, MBEDTLS_CIPHER_ID_AES, key, 8 * sizeof(key)) == 0
        && mbedtls_gcm_auth_decrypt(&cipher, plaintext.size(), nonce, kNonceBytes, associated, sizeof(associated),
                                    tag, kTagBytes, ciphertext, plaintext.data()) == 0
        && std::any_of(plaintext.begin(), plaintext.end(), [](std::uint8_t byte) { return byte != 0; });
    mbedtls_gcm_free(&cipher);
    mbedtls_platform_zeroize(key, sizeof(key));
    mbedtls_platform_zeroize(shared, sizeof(shared));
    if (valid) {
        radioKey = plaintext;
        nextGeneration = generation;
    }
    mbedtls_platform_zeroize(plaintext.data(), plaintext.size());
    return valid;
}

}
}
