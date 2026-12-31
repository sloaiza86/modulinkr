#pragma once

#include "gateway_recovery_ticket.h"

namespace gateway_recovery_key {

using Uid = std::array<std::uint8_t, 6>;
using PublicKey = std::array<std::uint8_t, 65>;
using RandomBytes = bool (*)(std::uint8_t*, std::size_t);

enum class Status {
    Ready,
    InvalidIdentity,
    Corrupt,
    StorageUnavailable,
    CryptoUnavailable,
};

Status prepare(const Uid& uid, RandomBytes random, PublicKey& public_key);
Status readPublic(const Uid& uid, RandomBytes random, PublicKey& public_key);

bool open(const Uid& local_uid, const std::uint8_t* ticket, std::size_t ticket_length,
          const std::uint8_t* envelope, std::size_t envelope_length,
          const replacement::AuthorityKey& authority,
          const replacement::gateway_recovery::LiveChallenge& challenge,
          RandomBytes random, std::uint64_t now_ms, replacement::gateway_recovery::RadioKey& radio_key,
          std::uint32_t& next_generation);

}  // namespace gateway_recovery_key
