#pragma once

#include "configstore.h"
#include "lora.h"
#include "replacement_ticket.h"

namespace replacement {

bool seedReplacementRandom();
bool replacementRandom(std::uint8_t* output, std::size_t length);
bool pinReplacementAuthority(const Trust& trust);
bool readReplacementAuthority(const Uid& deployment, AuthorityKey& authority);

class CandidateRadio {
public:
    bool samePermit(const std::uint8_t* payload, std::uint64_t nowMs) const;
    bool begin(const std::uint8_t* payload, const Trust& trust, const ChallengePermit& permit,
               const Uid& physicalUid, const LocalBoot& boot, const configstore::ReplacementReceipt& receipt,
               const std::uint8_t* catalog, std::size_t length, std::uint64_t nowMs);
    bool evidence(std::uint64_t nowMs, BootEvidence& out) const;
    bool tick(LoraP2P& radio, std::uint64_t nowMs, std::int16_t minimumRssi);

private:
    bool handle(const LoraP2P::RxFrame& frame, LoraP2P& radio, std::uint64_t nowMs,
                std::int16_t minimumRssi);
    void send(LoraP2P& radio, std::uint64_t nowMs);

    Trust trust_{};
    ChallengePermit permit_{};
    LiveChallenge challenge_{};
    CandidateWelcomeLease welcome_{};
    configstore::ReplacementReceipt receipt_{};
    std::array<std::uint8_t, kPermitBytes> signedPermit_{};
    const std::uint8_t* catalog_{};
    std::size_t catalogSize_{};
    std::uint64_t nextTxMs_{};
    std::int16_t parentRssi_{};
    std::uint8_t parent_{};
    std::uint8_t nextPart_{};
    std::uint16_t sequence_{};
    bool permitNext_{};
    bool active_{};
};

}  // namespace replacement
