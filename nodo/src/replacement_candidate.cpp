#include "replacement_candidate.h"

#include <Preferences.h>
#include <algorithm>
#include <bootloader_random.h>
#include <cstring>
#include <esp_random.h>
#include <mbedtls/hmac_drbg.h>
#include <mbedtls/platform_util.h>

#include "replacement_radio.h"

namespace replacement {
namespace {

constexpr std::uint32_t kTrialWindowMs = kMaxTtl * 1000;
constexpr const char* kTrustNamespace = "replace-auth";
constexpr const char* kTrustRecord = "authority";

mbedtls_hmac_drbg_context randomContext;
bool randomReady{};

using AuthorityRecord = std::array<std::uint8_t, Uid{}.size() + AuthorityKey{}.size()>;

}  // namespace

bool seedReplacementRandom() {
    if (randomReady) return true;
    std::array<unsigned char, 48> seed{};
    bootloader_random_enable();
    esp_fill_random(seed.data(), seed.size());
    bootloader_random_disable();
    mbedtls_hmac_drbg_init(&randomContext);
    const auto* md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    randomReady = md && mbedtls_hmac_drbg_seed_buf(&randomContext, md, seed.data(), seed.size()) == 0;
    mbedtls_platform_zeroize(seed.data(), seed.size());
    return randomReady;
}

bool replacementRandom(std::uint8_t* output, std::size_t length) {
    return randomReady && mbedtls_hmac_drbg_random(&randomContext, output, length) == 0;
}

bool pinReplacementAuthority(const Trust& trust) {
    if (!validAuthorityKey(trust.authorityKey)) return false;
    Preferences storage;
    if (!storage.begin(kTrustNamespace, false)) return false;
    AuthorityRecord expected{};
    std::copy(trust.deploymentUid.begin(), trust.deploymentUid.end(), expected.begin());
    std::copy(trust.authorityKey.begin(), trust.authorityKey.end(), expected.begin() + trust.deploymentUid.size());
    if (!storage.isKey(kTrustRecord)) {
        return storage.putBytes(kTrustRecord, expected.data(), expected.size()) == expected.size();
    }
    AuthorityRecord current{};
    return storage.getBytesLength(kTrustRecord) == current.size()
        && storage.getBytes(kTrustRecord, current.data(), current.size()) == current.size()
        && current == expected;
}

bool readReplacementAuthority(const Uid& deployment, AuthorityKey& authority) {
    Preferences storage;
    AuthorityRecord record{};
    if (!storage.begin(kTrustNamespace, true) || storage.getBytesLength(kTrustRecord) != record.size()
            || storage.getBytes(kTrustRecord, record.data(), record.size()) != record.size()
            || !std::equal(deployment.begin(), deployment.end(), record.begin())) return false;
    std::copy_n(record.begin() + deployment.size(), authority.size(), authority.begin());
    return true;
}

bool CandidateRadio::samePermit(const std::uint8_t* payload, std::uint64_t nowMs) const {
    BootEvidence admitted;
    return active_ && (challenge_.pending(nowMs) || welcome_.evidence(nowMs, admitted))
        && std::equal(signedPermit_.begin(), signedPermit_.end(), payload);
}

bool CandidateRadio::begin(const std::uint8_t* payload, const Trust& trust, const ChallengePermit& permit,
                           const Uid& physicalUid, const LocalBoot& boot,
                           const configstore::ReplacementReceipt& receipt, const std::uint8_t* catalog,
                           std::size_t length, std::uint64_t nowMs) {
    using namespace replacement_radio;
    const auto& previousBoot = challenge_.evidence();
    if (length == 0 || length > kMaximumChunk * kMaximumParts || !permit.matchesTrust(trust)
            || (active_ && (!permit.renews(permit_) || previousBoot.bootId != boot.bootId
                            || previousBoot.catalogTag != boot.catalogTag))
            || !beginCandidateWelcome(permit, physicalUid, boot, replacementRandom,
                                      nowMs, kTrialWindowMs, challenge_)) return false;
    trust_ = trust;
    permit_ = permit;
    welcome_ = {};
    receipt_ = receipt;
    std::copy_n(payload, signedPermit_.size(), signedPermit_.begin());
    catalog_ = catalog;
    catalogSize_ = length;
    parent_ = kRoot;
    parentRssi_ = -160;
    nextPart_ = 0;
    permitNext_ = true;
    nextTxMs_ = nowMs;
    active_ = true;
    return true;
}

bool CandidateRadio::evidence(std::uint64_t nowMs, BootEvidence& out) const {
    return active_ && welcome_.evidence(nowMs, out);
}

bool CandidateRadio::handle(const LoraP2P::RxFrame& frame, LoraP2P& radio, std::uint64_t nowMs,
                            std::int16_t minimumRssi) {
    using replacement_radio::Phase;
    if (frame.frame_type == protocol::kFrameBeacon) {
        if (!challenge_.pending(nowMs) || frame.rssi < minimumRssi
                || frame.hop_src == receipt_.origin) return false;
        const bool better = frame.hop_src == parent_ || frame.hop_src == replacement_radio::kRoot
            || (parent_ == replacement_radio::kRoot ? parentRssi_ < minimumRssi
                                                    : frame.rssi > parentRssi_ + 6);
        if (!better || !radio.selectReplacementParent(frame)) return false;
        if (parent_ != frame.hop_src) { permitNext_ = true; nextPart_ = 0; }
        parent_ = frame.hop_src;
        parentRssi_ = frame.rssi;
        return false;
    }
    const auto phase = replacement_radio::decodePayload(frame.payload, frame.payload_length);
    if (phase == Phase::Welcome) {
        if (acceptCandidateWelcome(frame.payload, frame.payload_length, trust_, nowMs, challenge_, welcome_)) {
            permitNext_ = true;
            nextTxMs_ = nowMs + 12000;
        }
        return false;
    }
    if (phase != Phase::Commit) return false;
    const auto& claims = permit_.claims();
    const Binding incumbent{claims.origin, claims.previousUid, claims.generation - 1, {}};
    Binding next;
    return welcome_.authorizeCommit(frame.payload, frame.payload_length, trust_, incumbent, nowMs, next)
            == CommitResult::Apply
        && configstore::releaseVerifiedReplacement(receipt_) == nullptr;
}

void CandidateRadio::send(LoraP2P& radio, std::uint64_t nowMs) {
    using namespace replacement_radio;
    const auto& nonce = challenge_.evidence().nonce;
    std::uint8_t message[kCatalogHeader + kMaximumChunk]{};
    std::size_t size = 0;
    const auto count = static_cast<std::uint8_t>((catalogSize_ + kMaximumChunk - 1) / kMaximumChunk);
    if (permitNext_) {
        std::copy(signedPermit_.begin(), signedPermit_.end(), message);
        std::copy(nonce.begin(), nonce.end(), message + signedPermit_.size());
        size = signedPermit_.size() + nonce.size();
    } else {
        const std::size_t offset = nextPart_ * kMaximumChunk;
        const std::size_t bytes = std::min(kMaximumChunk, catalogSize_ - offset);
        message[0] = kVersion;
        message[1] = static_cast<std::uint8_t>(replacement_radio::Phase::Catalog);
        const auto& operation = permit_.claims().operationId;
        std::copy(operation.begin(), operation.end(), message + 2);
        message[18] = nextPart_;
        message[19] = count;
        std::copy_n(catalog_ + offset, bytes, message + kCatalogHeader);
        size = kCatalogHeader + bytes;
    }
    if (radio.sendReplacementFrame(parent_, ++sequence_, message, static_cast<std::uint8_t>(size))
            != LoraP2P::Status::OK) {
        nextTxMs_ = nowMs + 500;
        return;
    }
    BootEvidence admitted;
    if (welcome_.evidence(nowMs, admitted)) {
        nextTxMs_ = nowMs + 12000;
        return;
    }
    if (permitNext_) permitNext_ = false;
    else if (++nextPart_ == count) { permitNext_ = true; nextPart_ = 0; }
    const auto airtime = radio.frameAirtimeMs(protocol::kSecOverhead + size);
    nextTxMs_ = nowMs + std::max<std::uint32_t>(1500, 3 * airtime + 500);
}

bool CandidateRadio::tick(LoraP2P& radio, std::uint64_t nowMs, std::int16_t minimumRssi) {
    if (!active_) return false;
    LoraP2P::RxFrame frame;
    while (radio.readReplacementFrame(frame)) {
        if (handle(frame, radio, nowMs, minimumRssi)) { active_ = false; return true; }
    }
    BootEvidence admitted;
    if (nowMs >= nextTxMs_ && (challenge_.pending(nowMs) || welcome_.evidence(nowMs, admitted))) {
        send(radio, nowMs);
    }
    return false;
}

}  // namespace replacement
