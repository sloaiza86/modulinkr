#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace gateway_recovery_radio {

constexpr std::uint8_t kType = 0x3A;
constexpr std::uint8_t kVersion = 1;
constexpr std::size_t kUidBytes = 6;
constexpr std::size_t kOperationBytes = 16;
constexpr std::size_t kHeaderBytes = 2 + kOperationBytes;
constexpr std::size_t kInvitationBytes = 111;
constexpr std::size_t kChallengeBytes = 26;
constexpr std::size_t kTicketBytes = 166;
constexpr std::size_t kEnvelopeBytes = 109;
constexpr std::uint32_t kLifetimeMs = 600000;

using Uid = std::array<std::uint8_t, kUidBytes>;
using Operation = std::array<std::uint8_t, kOperationBytes>;

enum class Phase : std::uint8_t { Invalid, Invitation, Challenge, Ticket, Envelope };

struct Invitation {
    Uid deployment{};
    Uid previous{};
    Uid replacement{};
    Operation operation{};
    std::uint32_t generation = 0;
    std::uint32_t issued_at = 0;
    std::uint32_t expires_at = 0;
};

bool present(const std::uint8_t* bytes, std::size_t size);
std::uint32_t read32(const std::uint8_t* bytes);
Phase decodePayload(const std::uint8_t* payload, std::size_t size);
bool decodeInvitation(const std::uint8_t* payload, std::size_t size, Invitation& out);

}
