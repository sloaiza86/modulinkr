#include "replacement_ticket.h"
#include "gateway_recovery_ticket.h"

#include <algorithm>
#include <cstring>
#include <limits>

#include <mbedtls/bignum.h>
#include <mbedtls/ecdsa.h>
#include <mbedtls/ecp.h>
#include <mbedtls/md.h>

namespace replacement {
namespace {

constexpr std::uint8_t kVersion = 1;
constexpr std::size_t kCommonBytes = 87;
constexpr std::size_t kScalarBytes = 32;
constexpr std::size_t kSignatureBytes = 2 * kScalarBytes;
constexpr std::size_t kEvidenceBodyBytes = kEvidenceTicketBytes - kSignatureBytes;
constexpr char kDomain[] = "ModuLinkr node replacement ticket v1";

static_assert(kPermitBytes == kCommonBytes + kSignatureBytes, "Unexpected permit length");
static_assert(kEvidenceBodyBytes == kCommonBytes + 4 + 8 + 16, "Unexpected evidence length");

constexpr std::uint8_t kCurveOrder[kScalarBytes] = {
    0xff, 0xff, 0xff, 0xff, 0x00, 0x00, 0x00, 0x00,
    0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
    0xbc, 0xe6, 0xfa, 0xad, 0xa7, 0x17, 0x9e, 0x84,
    0xf3, 0xb9, 0xca, 0xc2, 0xfc, 0x63, 0x25, 0x51,
};

constexpr std::uint8_t kHalfCurveOrder[kScalarBytes] = {
    0x7f, 0xff, 0xff, 0xff, 0x80, 0x00, 0x00, 0x00,
    0x7f, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
    0xde, 0x73, 0x7d, 0x56, 0xd3, 0x8b, 0xcf, 0x42,
    0x79, 0xdc, 0xe5, 0x61, 0x7e, 0x31, 0x92, 0xa8,
};

bool hasNonzeroByte(const std::uint8_t* bytes, std::size_t length) {
    return std::any_of(bytes, bytes + length, [](std::uint8_t value) { return value != 0; });
}

template <std::size_t Length>
bool hasNonzeroByte(const std::array<std::uint8_t, Length>& bytes) {
    return hasNonzeroByte(bytes.data(), bytes.size());
}

template <std::size_t Length>
std::array<std::uint8_t, Length> readBytes(const std::uint8_t* bytes) {
    std::array<std::uint8_t, Length> value;
    std::copy_n(bytes, value.size(), value.begin());
    return value;
}

std::uint32_t readLittle32(const std::uint8_t* bytes) {
    return static_cast<std::uint32_t>(bytes[0])
        | (static_cast<std::uint32_t>(bytes[1]) << 8)
        | (static_cast<std::uint32_t>(bytes[2]) << 16)
        | (static_cast<std::uint32_t>(bytes[3]) << 24);
}

std::size_t packetLength(Phase phase) {
    switch (phase) {
        case Phase::Permit:
            return kPermitBytes;
        case Phase::Commit:
        case Phase::Welcome:
        case Phase::RelayAdmission:
        case Phase::MqttPrepare:
            return kEvidenceTicketBytes;
    }
    return 0;
}

Claims readClaims(const std::uint8_t* packet, Phase phase) {
    Claims claims;
    claims.phase = phase;
    claims.deploymentUid = readBytes<6>(packet + 2);
    claims.gatewayUid = readBytes<6>(packet + 8);
    claims.origin = packet[14];
    claims.previousUid = readBytes<6>(packet + 15);
    claims.candidateUid = readBytes<6>(packet + 21);
    claims.operationId = readBytes<16>(packet + 27);
    claims.generation = readLittle32(packet + 43);
    claims.issuedAt = readLittle32(packet + 47);
    claims.expiresAt = readLittle32(packet + 51);
    claims.configHash = readBytes<32>(packet + 55);
    if (phase != Phase::Permit) {
        claims.evidence.bootId = readLittle32(packet + kCommonBytes);
        claims.evidence.catalogTag = readBytes<8>(packet + kCommonBytes + 4);
        claims.evidence.nonce = readBytes<16>(packet + kCommonBytes + 4 + 8);
    }
    return claims;
}

bool validClaims(const Claims& claims) {
    return hasNonzeroByte(claims.deploymentUid)
        && hasNonzeroByte(claims.gatewayUid)
        && hasNonzeroByte(claims.previousUid)
        && hasNonzeroByte(claims.candidateUid)
        && claims.gatewayUid != claims.previousUid
        && claims.gatewayUid != claims.candidateUid
        && claims.previousUid != claims.candidateUid
        && claims.origin > 0 && claims.origin < 255
        && hasNonzeroByte(claims.operationId)
        && claims.generation > 0
        && claims.issuedAt > 0
        && claims.expiresAt > claims.issuedAt
        && claims.expiresAt - claims.issuedAt <= kMaxTtl
        && (claims.phase == Phase::Permit
            || (claims.evidence.bootId > 0 && hasNonzeroByte(claims.evidence.nonce)));
}

bool withinValidity(const Claims& claims, std::uint32_t now) {
    return now > 0 && claims.issuedAt <= now && now < claims.expiresAt;
}

bool canonicalSignature(const std::uint8_t* signature) {
    const auto* second = signature + kScalarBytes;
    return hasNonzeroByte(signature, kScalarBytes)
        && hasNonzeroByte(second, kScalarBytes)
        && std::memcmp(signature, kCurveOrder, kScalarBytes) < 0
        && std::memcmp(second, kHalfCurveOrder, kScalarBytes) <= 0;
}

bool loadAuthorityKey(const AuthorityKey& authority, mbedtls_ecp_group& group, mbedtls_ecp_point& point) {
    return authority[0] == 4 && mbedtls_ecp_group_load(&group, MBEDTLS_ECP_DP_SECP256R1) == 0
        && mbedtls_ecp_point_read_binary(&group, &point, authority.data(), authority.size()) == 0
        && mbedtls_ecp_check_pubkey(&group, &point) == 0;
}

template <std::size_t DomainLength>
VerifyResult verifySignature(const AuthorityKey& authority, const std::uint8_t* packet,
                             std::size_t bodyLength, const char (&domain)[DomainLength]) {
    if (authority[0] != 4) {
        return VerifyResult::InvalidAuthority;
    }

    const auto* signature = packet + bodyLength;
    if (!canonicalSignature(signature)) {
        return VerifyResult::InvalidSignature;
    }

    // El NUL del dominio separa el prefijo firmado del cuerpo binario.
    std::uint8_t signedInput[DomainLength + kEvidenceBodyBytes];
    std::memcpy(signedInput, domain, DomainLength);
    std::memcpy(signedInput + DomainLength, packet, bodyLength);
    std::uint8_t digest[32];
    const auto* algorithm = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (algorithm == nullptr
            || mbedtls_md(algorithm, signedInput, DomainLength + bodyLength, digest) != 0) {
        return VerifyResult::InvalidSignature;
    }

    mbedtls_ecp_group group;
    mbedtls_ecp_point point;
    mbedtls_mpi first;
    mbedtls_mpi second;
    mbedtls_ecp_group_init(&group);
    mbedtls_ecp_point_init(&point);
    mbedtls_mpi_init(&first);
    mbedtls_mpi_init(&second);

    auto result = VerifyResult::InvalidAuthority;
    if (loadAuthorityKey(authority, group, point)) {
        const bool validSignature = mbedtls_mpi_read_binary(&first, signature, kScalarBytes) == 0
            && mbedtls_mpi_read_binary(&second, signature + kScalarBytes, kScalarBytes) == 0
            && mbedtls_ecdsa_verify(&group, digest, sizeof(digest), &point, &first, &second) == 0;
        result = validSignature ? VerifyResult::Valid : VerifyResult::InvalidSignature;
    }

    mbedtls_mpi_free(&second);
    mbedtls_mpi_free(&first);
    mbedtls_ecp_point_free(&point);
    mbedtls_ecp_group_free(&group);
    return result;
}

VerifyResult verifySignature(const AuthorityKey& authority, const std::uint8_t* packet,
                             std::size_t bodyLength) {
    return verifySignature(authority, packet, bodyLength, kDomain);
}

VerifyResult parseClaims(const std::uint8_t* packet, std::size_t length, Phase expectedPhase,
                         const Trust& trust, Claims& claims) {
    if (packet == nullptr || length == 0 || length != packetLength(expectedPhase)
            || packet[0] != kVersion || packet[1] != static_cast<std::uint8_t>(expectedPhase)) {
        return VerifyResult::InvalidPacket;
    }

    claims = readClaims(packet, expectedPhase);
    if (!validClaims(claims)) {
        return VerifyResult::InvalidPacket;
    }
    if (claims.deploymentUid != trust.deploymentUid || claims.gatewayUid != trust.gatewayUid) {
        return VerifyResult::ScopeMismatch;
    }
    return VerifyResult::Valid;
}

VerifyResult verifySignedClaims(const std::uint8_t* packet, std::size_t length, Phase expectedPhase,
                                const Trust& trust, Claims& claims) {
    const auto parsed = parseClaims(packet, length, expectedPhase, trust, claims);
    if (parsed != VerifyResult::Valid) {
        return parsed;
    }
    return verifySignature(trust.authorityKey, packet, length - kSignatureBytes);
}

bool isNextBinding(const Claims& claims, const Binding& incumbent) {
    return claims.origin == incumbent.origin && claims.previousUid == incumbent.uid
        && incumbent.generation != std::numeric_limits<std::uint32_t>::max()
        && claims.generation == incumbent.generation + 1;
}

bool canAdmit(const Claims& claims, const Binding& incumbent) {
    return isNextBinding(claims, incumbent) || isAppliedBinding(claims, incumbent);
}

bool isCurrentTicket(const VerifiedTicket& ticket, Phase phase, std::uint32_t now) {
    return ticket.valid() && ticket.claims().phase == phase && withinValidity(ticket.claims(), now);
}

bool sameEvidence(const BootEvidence& first, const BootEvidence& second) {
    return first.bootId == second.bootId && first.catalogTag == second.catalogTag && first.nonce == second.nonce;
}

bool withinMonotonicWindow(std::uint64_t startedAtMs, std::uint32_t durationMs, std::uint64_t nowMs) {
    return nowMs >= startedAtMs && nowMs - startedAtMs < durationMs;
}

std::uint32_t lifetimeMs(std::uint32_t issuedAt, std::uint32_t expiresAt) {
    // La emisión UTC trunca a segundos. Se descarta el posible segundo parcial.
    return (expiresAt - issuedAt - 1) * 1000;
}

bool matchesEvidence(const Claims& permit, const Claims& proof, const BootEvidence& observed) {
    return static_cast<const AttemptIdentity&>(permit) == proof
        && permit.issuedAt <= proof.issuedAt
        && sameEvidence(proof.evidence, observed);
}

CommitResult resolveBinding(const Claims& claims, const Binding& current, Binding& next) {
    if (isAppliedBinding(claims, current)) {
        return CommitResult::AlreadyApplied;
    }
    if (!isNextBinding(claims, current)) {
        return CommitResult::GenerationConflict;
    }

    Binding updated;
    updated.origin = claims.origin;
    updated.uid = claims.candidateUid;
    updated.generation = claims.generation;
    updated.operationId = claims.operationId;
    next = updated;
    return CommitResult::Apply;
}

CommitResult verifyLiveCommit(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                              const ChallengePermit& permit, const BootEvidence& evidence,
                              std::uint64_t startedAtMs, std::uint32_t leaseMs, std::uint32_t basisIssuedAt,
                              const Binding& current, std::uint64_t nowMs, Binding& next) {
    Claims proof;
    if (evidence.bootId == 0 || !permit.matchesTrust(trust)
            || !withinMonotonicWindow(startedAtMs, leaseMs, nowMs)
            || verifySignedClaims(packet, length, Phase::Commit, trust, proof) != VerifyResult::Valid
            || !matchesEvidence(permit.claims(), proof, evidence)
            || proof.issuedAt < basisIssuedAt || proof.expiresAt > permit.claims().expiresAt) {
        return CommitResult::EvidenceMismatch;
    }
    // El ancla firmada es posterior al nonce. Su duración hasta el vencimiento
    // del COMMIT se mide desde la generación local de ese nonce.
    const std::uint32_t maxDelayMs = lifetimeMs(basisIssuedAt, proof.expiresAt);
    if (!withinMonotonicWindow(startedAtMs, maxDelayMs, nowMs)) {
        return CommitResult::EvidenceMismatch;
    }
    return resolveBinding(proof, current, next);
}

}  // namespace

bool validAuthorityKey(const AuthorityKey& authority) {
    mbedtls_ecp_group group;
    mbedtls_ecp_point point;
    mbedtls_ecp_group_init(&group);
    mbedtls_ecp_point_init(&point);
    const bool valid = loadAuthorityKey(authority, group, point);
    mbedtls_ecp_point_free(&point);
    mbedtls_ecp_group_free(&group);
    return valid;
}

VerifyResult verifyTicket(const std::uint8_t* packet, std::size_t length, Phase expectedPhase,
                          const Trust& trust, std::uint32_t now, VerifiedTicket& ticket) {
    ticket = VerifiedTicket{};
    Claims claims;
    const auto parsed = parseClaims(packet, length, expectedPhase, trust, claims);
    if (parsed != VerifyResult::Valid) {
        return parsed;
    }
    if (!withinValidity(claims, now)) {
        return VerifyResult::OutsideValidity;
    }
    const auto result = verifySignature(trust.authorityKey, packet, length - kSignatureBytes);
    if (result != VerifyResult::Valid) {
        return result;
    }
    ticket.claims_ = claims;
    ticket.authorityKey_ = trust.authorityKey;
    ticket.valid_ = true;
    return VerifyResult::Valid;
}

bool AttemptIdentity::operator==(const AttemptIdentity& other) const {
    return deploymentUid == other.deploymentUid && gatewayUid == other.gatewayUid
        && origin == other.origin && previousUid == other.previousUid && candidateUid == other.candidateUid
        && operationId == other.operationId && generation == other.generation && configHash == other.configHash;
}

bool isAppliedBinding(const AttemptIdentity& attempt, const Binding& binding) {
    return attempt.origin == binding.origin && attempt.candidateUid == binding.uid
        && attempt.generation == binding.generation && attempt.operationId == binding.operationId;
}

bool authorizeRegistration(const VerifiedTicket& permit, const Binding& incumbent,
                           std::uint32_t now) {
    if (!isCurrentTicket(permit, Phase::Permit, now)) {
        return false;
    }
    return isNextBinding(permit.claims(), incumbent);
}

bool authorizeWelcome(const VerifiedTicket& permit, const VerifiedTicket& welcome,
                      const Binding& incumbent, const BootEvidence& observed, std::uint32_t now) {
    return authorizeRegistration(permit, incumbent, now)
        && isCurrentTicket(welcome, Phase::Welcome, now)
        && permit.sameAuthority(welcome)
        && matchesEvidence(permit.claims(), welcome.claims(), observed);
}

bool ChallengePermit::matchesTrust(const Trust& trust) const {
    return valid_ && claims_.deploymentUid == trust.deploymentUid && claims_.gatewayUid == trust.gatewayUid
        && authorityKey_ == trust.authorityKey;
}

bool ChallengePermit::renews(const ChallengePermit& previous) const {
    return valid_ && previous.valid_ && authorityKey_ == previous.authorityKey_
        && static_cast<const AttemptIdentity&>(claims_) == previous.claims_
        && claims_.issuedAt >= previous.claims_.expiresAt;
}

VerifyResult verifyChallengePermit(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                                   ChallengePermit& permit) {
    permit = ChallengePermit{};
    Claims claims;
    const auto result = verifySignedClaims(packet, length, Phase::Permit, trust, claims);
    if (result == VerifyResult::Valid) {
        permit.claims_ = claims;
        permit.authorityKey_ = trust.authorityKey;
        permit.valid_ = true;
    }
    return result;
}

bool LiveChallenge::pending(std::uint64_t nowMs) const {
    return !consumed_ && withinMonotonicWindow(startedAtMs_, responseWindowMs_, nowMs);
}

bool LiveChallenge::open(const ChallengePermit& permit, Phase phase, const LocalBoot& local,
                         SecureRandom random, std::uint64_t nowMs, std::uint32_t responseWindowMs) {
    const bool renewal = permit.renews(permit_) && phase_ == phase
        && evidence_.bootId == local.bootId && evidence_.catalogTag == local.catalogTag;
    if (!permit.valid() || local.bootId == 0 || random == nullptr || responseWindowMs == 0
            || responseWindowMs > kMaxTtl * 1000 || (pending(nowMs) && !renewal)
            || (responseWindowMs_ != 0 && nowMs < startedAtMs_)) {
        return false;
    }

    BootEvidence evidence;
    evidence.bootId = local.bootId;
    evidence.catalogTag = local.catalogTag;
    if (!random(evidence.nonce.data(), evidence.nonce.size()) || !hasNonzeroByte(evidence.nonce)
            || evidence.nonce == evidence_.nonce) {
        return false;
    }
    evidence_ = evidence;
    permit_ = permit;
    phase_ = phase;
    startedAtMs_ = nowMs;
    responseWindowMs_ = responseWindowMs;
    consumed_ = false;
    return true;
}

bool LiveChallenge::match(const std::uint8_t* packet, std::size_t length, Phase phase,
                          const Trust& trust, std::uint64_t nowMs, Claims& proof) const {
    if (phase_ != phase || !pending(nowMs) || !permit_.matchesTrust(trust)
            || verifySignedClaims(packet, length, phase, trust, proof) != VerifyResult::Valid
            || !matchesEvidence(permit_.claims(), proof, evidence_)
            || proof.expiresAt > permit_.claims().expiresAt) {
        return false;
    }
    // El servidor sólo pudo firmar tras recibir el nonce. Desde su creación
    // se consume la ventana firmada, incluido el tránsito de la respuesta.
    return withinMonotonicWindow(startedAtMs_, lifetimeMs(proof.issuedAt, proof.expiresAt), nowMs);
}

bool beginRelayChallenge(const ChallengePermit& permit, const Binding& incumbent, const LocalBoot& local,
                         SecureRandom random, std::uint64_t nowMs, std::uint32_t responseWindowMs,
                         LiveChallenge& challenge) {
    return permit.valid() && canAdmit(permit.claims(), incumbent)
        && challenge.open(permit, Phase::RelayAdmission, local, random, nowMs, responseWindowMs);
}

bool beginCandidateWelcome(const ChallengePermit& permit, const Uid& physicalUid, const LocalBoot& local,
                           SecureRandom random, std::uint64_t nowMs, std::uint32_t responseWindowMs,
                           LiveChallenge& challenge) {
    return permit.valid() && permit.claims().candidateUid == physicalUid
        && challenge.open(permit, Phase::Welcome, local, random, nowMs, responseWindowMs);
}

VerifyResult verifyUsbChallengePermit(const std::uint8_t* packet, std::size_t length,
                                      const Uid& deployment, const AuthorityKey& authority,
                                      Trust& trust, ChallengePermit& permit) {
    if (packet == nullptr || length != kPermitBytes) return VerifyResult::InvalidPacket;
    const Trust expected{deployment, readClaims(packet, Phase::Permit).gatewayUid, authority};
    const auto result = verifyChallengePermit(packet, length, expected, permit);
    if (result == VerifyResult::Valid) trust = expected;
    return result;
}

bool acceptCandidateWelcome(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                            std::uint64_t nowMs, LiveChallenge& challenge, CandidateWelcomeLease& lease) {
    Claims proof;
    if (!challenge.match(packet, length, Phase::Welcome, trust, nowMs, proof)) {
        return false;
    }
    lease.permit_ = challenge.permit_;
    lease.evidence_ = challenge.evidence_;
    lease.startedAtMs_ = challenge.startedAtMs_;
    lease.lifetimeMs_ = std::min(challenge.responseWindowMs_, lifetimeMs(proof.issuedAt, proof.expiresAt));
    lease.welcomeIssuedAt_ = proof.issuedAt;
    challenge.consumed_ = true;
    return true;
}

CommitResult CandidateWelcomeLease::authorizeCommit(const std::uint8_t* packet, std::size_t length,
                                                     const Trust& trust, const Binding& current,
                                                     std::uint64_t nowMs, Binding& next) const {
    return verifyLiveCommit(packet, length, trust, permit_, evidence_, startedAtMs_, lifetimeMs_,
                            welcomeIssuedAt_, current, nowMs, next);
}

bool CandidateWelcomeLease::evidence(std::uint64_t nowMs, BootEvidence& out) const {
    if (evidence_.bootId == 0 || !withinMonotonicWindow(startedAtMs_, lifetimeMs_, nowMs)) return false;
    out = evidence_;
    return true;
}

bool RelayAdmission::allowsCandidateRegistration(const AttemptIdentity& attempt, const Trust& trust,
                                                 const Binding& incumbent, std::uint64_t nowMs) const {
    return permit_.matchesTrust(trust) && canAdmit(permit_.claims(), incumbent)
        && static_cast<const AttemptIdentity&>(permit_.claims()) == attempt
        && withinMonotonicWindow(startedAtMs_, lifetimeMs_, nowMs);
}

bool RelayAdmission::observeCandidate(const AttemptIdentity& attempt, const Trust& trust,
                                      const Binding& incumbent, const BootEvidence& evidence,
                                      std::uint64_t nowMs) {
    if (!allowsCandidateRegistration(attempt, trust, incumbent, nowMs)
            || evidence.bootId == 0 || !hasNonzeroByte(evidence.nonce)) {
        return false;
    }
    if (candidateEvidence_.bootId != 0) {
        return sameEvidence(candidateEvidence_, evidence);
    }
    candidateEvidence_ = evidence;
    return true;
}

bool RelayAdmission::allowsWelcome(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                                   const Binding& incumbent, std::uint64_t nowMs) const {
    Claims proof;
    if (candidateEvidence_.bootId == 0
            || !allowsCandidateRegistration(permit_.claims(), trust, incumbent, nowMs)
            || verifySignedClaims(packet, length, Phase::Welcome, trust, proof) != VerifyResult::Valid
            || !matchesEvidence(permit_.claims(), proof, candidateEvidence_)
            || proof.issuedAt < admissionIssuedAt_ || proof.expiresAt > permit_.claims().expiresAt) return false;
    return withinMonotonicWindow(startedAtMs_, lifetimeMs(admissionIssuedAt_, proof.expiresAt), nowMs);
}

bool verifyTransitRelayAdmission(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                                 const OperationId& operation, const BootEvidence& evidence) {
    Claims proof;
    return parseClaims(packet, length, Phase::RelayAdmission, trust, proof) == VerifyResult::Valid
        && proof.operationId == operation && sameEvidence(proof.evidence, evidence)
        && verifySignature(trust.authorityKey, packet, length - kSignatureBytes) == VerifyResult::Valid;
}

CommitResult RelayAdmission::authorizeCommit(const std::uint8_t* packet, std::size_t length,
                                              const Trust& trust, const Binding& current,
                                              std::uint64_t nowMs, Binding& next) const {
    return verifyLiveCommit(packet, length, trust, permit_, candidateEvidence_, startedAtMs_,
                            lifetimeMs_, admissionIssuedAt_, current, nowMs, next);
}

bool authorizeRelayAdmission(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                             const Binding& incumbent, std::uint64_t nowMs, LiveChallenge& challenge,
                             RelayAdmission& admission) {
    Claims proof;
    if (!challenge.match(packet, length, Phase::RelayAdmission, trust, nowMs, proof)
            || !canAdmit(challenge.permit_.claims(), incumbent)) {
        return false;
    }
    admission.permit_ = challenge.permit_;
    admission.startedAtMs_ = challenge.startedAtMs_;
    admission.lifetimeMs_ = std::min(challenge.responseWindowMs_, lifetimeMs(proof.issuedAt, proof.expiresAt));
    admission.admissionIssuedAt_ = proof.issuedAt;
    admission.candidateEvidence_ = BootEvidence{};
    challenge.consumed_ = true;
    return true;
}

CommitResult authorizeCommit(const VerifiedTicket& permit, const VerifiedTicket& commit,
                             const Binding& current, const BootEvidence& observed,
                             std::uint32_t now, Binding& next) {
    if (!isCurrentTicket(permit, Phase::Permit, now) || !isCurrentTicket(commit, Phase::Commit, now)
            || !permit.sameAuthority(commit)
            || !matchesEvidence(permit.claims(), commit.claims(), observed)) {
        return CommitResult::EvidenceMismatch;
    }

    return resolveBinding(commit.claims(), current, next);
}

namespace gateway_recovery {

VerifyResult verifyInvitation(const std::uint8_t* packet, std::size_t length,
                              const AuthorityKey& authority, const Uid& deployment,
                              std::uint32_t currentGeneration, std::uint32_t nowUtc, Invitation& invitation) {
    constexpr char domain[] = "ModuLinkr gateway recovery invitation v1";
    constexpr std::size_t signedBytes = kInvitationBytes - kSignatureBytes;
    static_assert(signedBytes == 47 && signedBytes <= kEvidenceBodyBytes, "Unexpected recovery invitation length");
    invitation = {};
    if (packet == nullptr || length != kInvitationBytes || packet[0] != 1) return VerifyResult::InvalidPacket;
    Invitation parsed;
    parsed.deploymentUid = readBytes<6>(packet + 1);
    parsed.previousUid = readBytes<6>(packet + 7);
    parsed.replacementUid = readBytes<6>(packet + 13);
    parsed.operationId = readBytes<16>(packet + 19);
    parsed.generation = readLittle32(packet + 35);
    parsed.issuedAt = readLittle32(packet + 39);
    parsed.expiresAt = readLittle32(packet + 43);
    if (!hasNonzeroByte(parsed.deploymentUid) || !hasNonzeroByte(parsed.previousUid)
            || !hasNonzeroByte(parsed.replacementUid) || parsed.previousUid == parsed.replacementUid
            || !hasNonzeroByte(parsed.operationId) || parsed.issuedAt == 0
            || parsed.expiresAt <= parsed.issuedAt || parsed.expiresAt - parsed.issuedAt > kMaxTtl) {
        return VerifyResult::InvalidPacket;
    }
    if (parsed.deploymentUid != deployment || parsed.generation <= currentGeneration) return VerifyResult::ScopeMismatch;
    if (nowUtc && (nowUtc < parsed.issuedAt || nowUtc >= parsed.expiresAt)) return VerifyResult::OutsideValidity;
    const auto result = verifySignature(authority, packet, signedBytes, domain);
    if (result == VerifyResult::Valid) invitation = parsed;
    return result;
}

VerifyResult verify(const std::uint8_t* ticket, std::size_t length,
                    const AuthorityKey& authority, const LiveChallenge& challenge,
                    const ConfigHash& envelopeHash, std::uint64_t nowMs,
                    std::uint32_t& nextGeneration) {
    constexpr char domain[] = "ModuLinkr gateway recovery ticket v1";
    constexpr std::size_t signedBytes = kTicketBytes - kSignatureBytes;
    static_assert(signedBytes == 70 + ConfigHash{}.size() && signedBytes <= kEvidenceBodyBytes,
                  "Unexpected recovery ticket length");
    nextGeneration = 0;
    if (ticket == nullptr || length != kTicketBytes || ticket[0] != 1
            || challenge.nodeId == 0 || challenge.nodeId == 255 || challenge.boot == 0
            || !hasNonzeroByte(challenge.deploymentUid) || !hasNonzeroByte(challenge.nodeUid)
            || !hasNonzeroByte(challenge.previousUid) || !hasNonzeroByte(challenge.replacementUid)
            || !hasNonzeroByte(challenge.operationId) || !hasNonzeroByte(challenge.nonce)
            || !hasNonzeroByte(envelopeHash)
            || challenge.nodeUid == challenge.previousUid || challenge.nodeUid == challenge.replacementUid
            || challenge.previousUid == challenge.replacementUid) {
        return VerifyResult::InvalidPacket;
    }
    if (nowMs < challenge.startedAtMs || nowMs - challenge.startedAtMs >= kChallengeLifetimeMs) {
        return VerifyResult::OutsideValidity;
    }
    const auto generation = readLittle32(ticket + 46);
    if (readBytes<6>(ticket + 1) != challenge.deploymentUid || ticket[7] != challenge.nodeId
            || readBytes<6>(ticket + 8) != challenge.nodeUid
            || readBytes<6>(ticket + 14) != challenge.previousUid
            || readBytes<6>(ticket + 20) != challenge.replacementUid
            || readBytes<16>(ticket + 26) != challenge.operationId
            || readLittle32(ticket + 42) != challenge.previousGeneration
            || generation <= challenge.previousGeneration || readLittle32(ticket + 50) != challenge.boot
            || readBytes<16>(ticket + 54) != challenge.nonce
            || readBytes<32>(ticket + 70) != envelopeHash) {
        return VerifyResult::ScopeMismatch;
    }
    const auto result = verifySignature(authority, ticket, signedBytes, domain);
    if (result == VerifyResult::Valid) nextGeneration = generation;
    return result;
}

}

}  // namespace replacement
