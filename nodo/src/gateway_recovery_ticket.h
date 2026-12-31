#pragma once

#include "replacement_ticket.h"

namespace replacement {
namespace gateway_recovery {

constexpr std::size_t kTicketBytes = 166;
constexpr std::size_t kEnvelopeBytes = 109;
constexpr std::size_t kInvitationBytes = 111;
constexpr std::uint64_t kChallengeLifetimeMs = 600000;
using RecoveryPrivateKey = std::array<std::uint8_t, 32>;
using RadioKey = std::array<std::uint8_t, 16>;

struct Invitation {
    Uid deploymentUid{};
    Uid previousUid{};
    Uid replacementUid{};
    OperationId operationId{};
    std::uint32_t generation{};
    std::uint32_t issuedAt{};
    std::uint32_t expiresAt{};
};

VerifyResult verifyInvitation(const std::uint8_t* packet, std::size_t length,
                              const AuthorityKey& authority, const Uid& deployment,
                              std::uint32_t currentGeneration, std::uint32_t nowUtc, Invitation& invitation);

struct LiveChallenge {
    Uid deploymentUid{};
    std::uint8_t nodeId{};
    Uid nodeUid{};
    Uid previousUid{};
    Uid replacementUid{};
    OperationId operationId{};
    std::uint32_t previousGeneration{};
    std::uint32_t boot{};
    std::array<std::uint8_t, 16> nonce{};
    std::uint64_t startedAtMs{};
};

VerifyResult verify(const std::uint8_t* ticket, std::size_t length,
                    const AuthorityKey& authority, const LiveChallenge& challenge,
                    const ConfigHash& envelopeHash, std::uint64_t nowMs,
                    std::uint32_t& nextGeneration);

bool open(const std::uint8_t* ticket, std::size_t ticketLength, const std::uint8_t* envelope,
          std::size_t envelopeLength, const AuthorityKey& authority, const LiveChallenge& challenge,
          const RecoveryPrivateKey& recipient, SecureRandom random, std::uint64_t nowMs,
          RadioKey& radioKey, std::uint32_t& nextGeneration);

}
}
