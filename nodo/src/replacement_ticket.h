#pragma once

// Verificación de autorizaciones de sustitución firmadas por la autoridad del despliegue.

#include <array>
#include <cstddef>
#include <cstdint>

namespace replacement {

constexpr std::size_t kPermitBytes = 151;
constexpr std::size_t kEvidenceTicketBytes = 179;
constexpr std::uint32_t kMaxTtl = 600;

using Uid = std::array<std::uint8_t, 6>;
using AuthorityKey = std::array<std::uint8_t, 65>;
using OperationId = std::array<std::uint8_t, 16>;
using ConfigHash = std::array<std::uint8_t, 32>;
using SecureRandom = bool (*)(std::uint8_t*, std::size_t);

enum class Phase : std::uint8_t {
    Permit = 1,
    Commit = 2,
    Welcome = 3,
    RelayAdmission = 5,
    MqttPrepare = 7,
};

struct BootEvidence {
    std::uint32_t bootId{};
    std::array<std::uint8_t, 8> catalogTag{};
    std::array<std::uint8_t, 16> nonce{};
};

struct AttemptIdentity {
    Uid deploymentUid{};
    Uid gatewayUid{};
    std::uint8_t origin{};
    Uid previousUid{};
    Uid candidateUid{};
    OperationId operationId{};
    std::uint32_t generation{};
    ConfigHash configHash{};

    bool operator==(const AttemptIdentity& other) const;
};

struct Claims : AttemptIdentity {
    Phase phase{};
    std::uint32_t issuedAt{};
    std::uint32_t expiresAt{};
    BootEvidence evidence{};
};

struct Binding {
    std::uint8_t origin{};
    Uid uid{};
    std::uint32_t generation{};
    OperationId operationId{};
};

bool isAppliedBinding(const AttemptIdentity& attempt, const Binding& binding);

struct Trust {
    Uid deploymentUid{};
    Uid gatewayUid{};
    AuthorityKey authorityKey{};
};

bool validAuthorityKey(const AuthorityKey& authority);

enum class VerifyResult {
    Valid,
    InvalidPacket,
    InvalidAuthority,
    InvalidSignature,
    ScopeMismatch,
    OutsideValidity,
};

class VerifiedTicket {
public:
    bool valid() const { return valid_; }
    const Claims& claims() const { return claims_; }
    bool sameAuthority(const VerifiedTicket& other) const { return authorityKey_ == other.authorityKey_; }

private:
    friend VerifyResult verifyTicket(const std::uint8_t*, std::size_t, Phase, const Trust&,
                                     std::uint32_t, VerifiedTicket&);

    bool valid_{};
    Claims claims_{};
    AuthorityKey authorityKey_{};
};

// Se requiere UTC de confianza. Cero representa una hora no disponible.
VerifyResult verifyTicket(const std::uint8_t* packet, std::size_t length, Phase expectedPhase,
                          const Trust& trust, std::uint32_t now, VerifiedTicket& ticket);

bool authorizeRegistration(const VerifiedTicket& permit, const Binding& incumbent,
                           std::uint32_t now);

bool authorizeWelcome(const VerifiedTicket& permit, const VerifiedTicket& welcome,
                      const Binding& incumbent, const BootEvidence& observed, std::uint32_t now);

// Sin UTC sólo se acredita un permiso para iniciar el intercambio de un desafío.
class ChallengePermit {
public:
    bool valid() const { return valid_; }
    const Claims& claims() const { return claims_; }
    bool matchesTrust(const Trust& trust) const;
    bool renews(const ChallengePermit& previous) const;

private:
    friend VerifyResult verifyChallengePermit(const std::uint8_t*, std::size_t, const Trust&,
                                              ChallengePermit&);

    bool valid_{};
    Claims claims_{};
    AuthorityKey authorityKey_{};
};

VerifyResult verifyChallengePermit(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                                   ChallengePermit& permit);

VerifyResult verifyUsbChallengePermit(const std::uint8_t* packet, std::size_t length,
                                      const Uid& deployment, const AuthorityKey& authority,
                                      Trust& trust, ChallengePermit& permit);

struct LocalBoot {
    std::uint32_t bootId{};
    std::array<std::uint8_t, 8> catalogTag{};
};

enum class CommitResult {
    Apply,
    AlreadyApplied,
    EvidenceMismatch,
    GenerationConflict,
};

class CandidateWelcomeLease;

class LiveChallenge {
public:
    LiveChallenge() = default;
    LiveChallenge(const LiveChallenge&) = delete;
    LiveChallenge& operator=(const LiveChallenge&) = delete;

    bool pending(std::uint64_t nowMs) const;
    const BootEvidence& evidence() const { return evidence_; }

private:
    friend bool beginRelayChallenge(const ChallengePermit&, const Binding&, const LocalBoot&,
                                    SecureRandom, std::uint64_t, std::uint32_t, LiveChallenge&);
    friend bool beginCandidateWelcome(const ChallengePermit&, const Uid&, const LocalBoot&,
                                      SecureRandom, std::uint64_t, std::uint32_t, LiveChallenge&);
    friend bool acceptCandidateWelcome(const std::uint8_t*, std::size_t, const Trust&,
                                       std::uint64_t, LiveChallenge&, CandidateWelcomeLease&);
    friend bool authorizeRelayAdmission(const std::uint8_t*, std::size_t, const Trust&,
                                        const Binding&, std::uint64_t, LiveChallenge&,
                                        class RelayAdmission&);

    bool open(const ChallengePermit& permit, Phase phase, const LocalBoot& local, SecureRandom random,
              std::uint64_t nowMs, std::uint32_t responseWindowMs);
    bool match(const std::uint8_t* packet, std::size_t length, Phase phase, const Trust& trust,
               std::uint64_t nowMs, Claims& proof) const;

    ChallengePermit permit_{};
    Phase phase_{};
    BootEvidence evidence_{};
    std::uint64_t startedAtMs_{};
    std::uint32_t responseWindowMs_{};
    bool consumed_{};
};

bool beginRelayChallenge(const ChallengePermit& permit, const Binding& incumbent, const LocalBoot& local,
                         SecureRandom random, std::uint64_t nowMs, std::uint32_t responseWindowMs,
                         LiveChallenge& challenge);

bool beginCandidateWelcome(const ChallengePermit& permit, const Uid& physicalUid, const LocalBoot& local,
                           SecureRandom random, std::uint64_t nowMs, std::uint32_t responseWindowMs,
                           LiveChallenge& challenge);

bool acceptCandidateWelcome(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                            std::uint64_t nowMs, LiveChallenge& challenge, CandidateWelcomeLease& lease);

class CandidateWelcomeLease {
public:
    bool evidence(std::uint64_t nowMs, BootEvidence& out) const;
    CommitResult authorizeCommit(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                                 const Binding& current, std::uint64_t nowMs, Binding& next) const;

private:
    friend bool acceptCandidateWelcome(const std::uint8_t*, std::size_t, const Trust&, std::uint64_t,
                                       LiveChallenge&, CandidateWelcomeLease&);

    ChallengePermit permit_{};
    BootEvidence evidence_{};
    std::uint64_t startedAtMs_{};
    std::uint32_t lifetimeMs_{};
    std::uint32_t welcomeIssuedAt_{};
};

class RelayAdmission {
public:
    bool allowsCandidateRegistration(const AttemptIdentity& attempt, const Trust& trust,
                                     const Binding& incumbent, std::uint64_t nowMs) const;
    bool observeCandidate(const AttemptIdentity& attempt, const Trust& trust, const Binding& incumbent,
                          const BootEvidence& evidence, std::uint64_t nowMs);
    bool allowsWelcome(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                       const Binding& incumbent, std::uint64_t nowMs) const;
    CommitResult authorizeCommit(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                                 const Binding& current, std::uint64_t nowMs, Binding& next) const;

private:
    friend bool authorizeRelayAdmission(const std::uint8_t*, std::size_t, const Trust&,
                                        const Binding&, std::uint64_t, LiveChallenge&, RelayAdmission&);

    ChallengePermit permit_{};
    std::uint64_t startedAtMs_{};
    std::uint32_t lifetimeMs_{};
    std::uint32_t admissionIssuedAt_{};
    BootEvidence candidateEvidence_{};
};

bool authorizeRelayAdmission(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                             const Binding& incumbent, std::uint64_t nowMs, LiveChallenge& challenge,
                             RelayAdmission& admission);

// Comprueba una respuesta en tránsito sin crear una concesión local.
bool verifyTransitRelayAdmission(const std::uint8_t* packet, std::size_t length, const Trust& trust,
                                 const OperationId& operation, const BootEvidence& evidence);

CommitResult authorizeCommit(const VerifiedTicket& permit, const VerifiedTicket& commit,
                             const Binding& current, const BootEvidence& observed,
                             std::uint32_t now, Binding& next);

}  // namespace replacement
