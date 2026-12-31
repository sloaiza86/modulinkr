#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "replacement_ticket.h"

namespace remotebackup {

constexpr size_t kOperationBytes = 16;
constexpr size_t kChallengeBytes = 16;
constexpr size_t kLegacyCommitBytes = 42;
constexpr size_t kTrackedCommitBytes = kLegacyCommitBytes + kOperationBytes;
constexpr size_t kAuthenticatedCommitBytes = kTrackedCommitBytes + 32;
constexpr size_t kQueryFieldsBytes = 8 + kOperationBytes + kChallengeBytes + 1;
constexpr size_t kQueryBytes = kQueryFieldsBytes + 32;
constexpr size_t kRecoveryQueryBytes = kQueryBytes + replacement::AuthorityKey{}.size();
constexpr size_t kEnvelopeOverhead = 12 + 16 + 1 + 4 + 32;
using Key = std::array<uint8_t, 32>;

constexpr bool isQueryLength(size_t length) {
    return length == kQueryBytes || length == kRecoveryQueryBytes;
}

struct Device {
    uint8_t deployment[6]{};
    uint8_t uid[6]{};
    uint8_t origin{};
    uint32_t boot{};
};

enum class Action : uint8_t { Fetch = 1, Ack = 2, RecoveryIdentity = 3, UsbAck = 4 };
struct Query {
    uint8_t request[4]{};
    uint8_t operation[kOperationBytes]{};
    uint8_t challenge[kChallengeBytes]{};
    Action action{};
    Key usb_digest{};
    bool has_authority{};
    replacement::AuthorityKey authority{};
};

bool setKey(const Device& device, const Key& key);
uint32_t keyRevision();
bool authorizeCommit(const Device& device, const uint8_t* payload, size_t size);
bool authenticateQuery(const Device& device, const uint8_t* payload, size_t size, Query& query, Key& seal_key);
bool sameQuery(const Query& left, const Query& right);
char* sealResponse(const Device& device, const Query& query, const Key& seal_key, size_t& output_length);

}  // namespace remotebackup
