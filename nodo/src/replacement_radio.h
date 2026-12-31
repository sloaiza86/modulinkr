#pragma once

// Formatos de radio para el intercambio provisional de sustitución.

#include <cstddef>
#include <cstdint>

namespace replacement_radio {

constexpr std::uint8_t kType = 0x39;
constexpr std::uint8_t kVirtual = 0;
constexpr std::uint8_t kRoot = 255;
constexpr std::uint8_t kVersion = 1;
constexpr std::size_t kUidBytes = 6;
constexpr std::size_t kNonceBytes = 16;
constexpr std::size_t kPermitBytes = 151;
constexpr std::size_t kProofBytes = 179;
constexpr std::size_t kCatalogHeader = 20;
constexpr std::size_t kMaximumChunk = 160;
constexpr std::uint8_t kMaximumParts = 13;
constexpr std::size_t kRelayChallengeBytes = 34;

enum class Phase : std::uint8_t {
    Invalid = 0,
    Permit = 1,
    Commit = 2,
    Welcome = 3,
    Catalog = 4,
    RelayAdmission = 5,
    RelayChallenge = 6,
};

inline bool nonzero(const std::uint8_t* octets, std::size_t count) {
    for (std::size_t index = 0; index < count; ++index) {
        if (octets[index] != 0) return true;
    }
    return false;
}

inline bool activeAddress(std::uint8_t address) {
    return address != kVirtual && address != kRoot;
}

inline bool candidateUplink(Phase phase) {
    return phase == Phase::Permit || phase == Phase::Catalog;
}

inline bool candidateDownlink(Phase phase) {
    return phase == Phase::Welcome || phase == Phase::Commit;
}

inline Phase decodePayload(const std::uint8_t* payload, std::size_t size) {
    if (payload == nullptr || size < 2 || payload[0] != kVersion) return Phase::Invalid;
    const auto phase = static_cast<Phase>(payload[1]);
    switch (phase) {
        case Phase::Permit:
            return size == kPermitBytes + kNonceBytes && nonzero(payload + kPermitBytes, kNonceBytes)
                ? phase : Phase::Invalid;
        case Phase::Welcome:
        case Phase::Commit:
        case Phase::RelayAdmission:
            return size == kProofBytes ? phase : Phase::Invalid;
        case Phase::RelayChallenge:
            return size == kRelayChallengeBytes && nonzero(payload + 2, kNonceBytes)
                && nonzero(payload + 2 + kNonceBytes, kNonceBytes) ? phase : Phase::Invalid;
        case Phase::Catalog: {
            if (size <= kCatalogHeader || size > kCatalogHeader + kMaximumChunk
                    || !nonzero(payload + 2, kNonceBytes)) return Phase::Invalid;
            const auto part = payload[18];
            const auto count = payload[19];
            return part < count && count <= kMaximumParts
                && (part + 1 == count || size == kCatalogHeader + kMaximumChunk) ? phase : Phase::Invalid;
        }
        case Phase::Invalid:
            return Phase::Invalid;
    }
    return Phase::Invalid;
}

}  // namespace replacement_radio
