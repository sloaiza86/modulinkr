#include "gateway_recovery_radio.h"

#include <algorithm>
#include <cstring>

namespace gateway_recovery_radio {

bool present(const std::uint8_t* bytes, std::size_t size) {
    return std::any_of(bytes, bytes + size, [](std::uint8_t byte) { return byte != 0; });
}

std::uint32_t read32(const std::uint8_t* bytes) {
    return std::uint32_t(bytes[0]) | (std::uint32_t(bytes[1]) << 8)
        | (std::uint32_t(bytes[2]) << 16) | (std::uint32_t(bytes[3]) << 24);
}

Phase decodePayload(const std::uint8_t* payload, std::size_t size) {
    if (!payload || size < kHeaderBytes || payload[0] != kVersion
            || !present(payload + 2, kOperationBytes)) return Phase::Invalid;
    const auto* body = payload + kHeaderBytes;
    switch (static_cast<Phase>(payload[1])) {
        case Phase::Invitation: {
            if (size != kHeaderBytes + kInvitationBytes || body[0] != kVersion
                    || !present(body + 1, kUidBytes) || !present(body + 7, kUidBytes)
                    || !present(body + 13, kUidBytes)
                    || !std::memcmp(body + 7, body + 13, kUidBytes)
                    || std::memcmp(body + 19, payload + 2, kOperationBytes)
                    || !read32(body + 35)) return Phase::Invalid;
            const auto issued = read32(body + 39);
            const auto expires = read32(body + 43);
            return issued && expires > issued && expires - issued <= kLifetimeMs / 1000
                ? Phase::Invitation : Phase::Invalid;
        }
        case Phase::Challenge:
            return size == kHeaderBytes + kChallengeBytes && present(body, kUidBytes)
                && present(body + kUidBytes + 4, kOperationBytes) ? Phase::Challenge : Phase::Invalid;
        case Phase::Ticket:
            return size == kHeaderBytes + kTicketBytes && body[0] == kVersion
                && !std::memcmp(body + 26, payload + 2, kOperationBytes) ? Phase::Ticket : Phase::Invalid;
        case Phase::Envelope:
            return size == kHeaderBytes + kEnvelopeBytes && body[0] == 4 ? Phase::Envelope : Phase::Invalid;
        case Phase::Invalid:
            break;
    }
    return Phase::Invalid;
}

bool decodeInvitation(const std::uint8_t* payload, std::size_t size, Invitation& out) {
    if (decodePayload(payload, size) != Phase::Invitation) return false;
    const auto* body = payload + kHeaderBytes;
    std::copy_n(body + 1, kUidBytes, out.deployment.begin());
    std::copy_n(body + 7, kUidBytes, out.previous.begin());
    std::copy_n(body + 13, kUidBytes, out.replacement.begin());
    std::copy_n(body + 19, kOperationBytes, out.operation.begin());
    out.generation = read32(body + 35);
    out.issued_at = read32(body + 39);
    out.expires_at = read32(body + 43);
    return true;
}

}
