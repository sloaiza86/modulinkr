#pragma once

// Despacho de sustitución en un repetidor con rutas efímeras separadas.

#include "replacement_radio.h"
#include "replacement_ticket.h"

namespace replacement_relay {

struct Peer {
    std::uint8_t address{};
    replacement::Uid uid{};
    std::uint32_t bootId{};

    bool operator==(const Peer& other) const;
    bool operator!=(const Peer& other) const { return !(*this == other); }
};

struct Frame {
    Peer origin{};
    Peer transmitter{};
    std::uint8_t hopDestination{};
    std::uint8_t destination{};
    replacement::Uid destinationUid{};
    std::array<std::uint8_t, 8> catalogTag{};
    const std::uint8_t* payload{};
    std::size_t length{};
    std::uint8_t ttl{};
    std::uint8_t type{};
    std::uint8_t networkId{};
    std::uint16_t sequence{};
    std::uint32_t securityTimestamp{};
    std::uint32_t transmissionCounter{};
};

struct LocalIdentity {
    Peer peer{};
    std::array<std::uint8_t, 8> catalogTag{};
};

enum class BindingState : std::uint8_t { Existing, Missing, Unavailable };

struct Port {
    void* context{};
    bool (*trust)(void*, replacement::Trust&){};
    BindingState (*binding)(void*, std::uint8_t, replacement::Binding&){};
    bool (*seed)(void*, const replacement::Binding&){};
    bool (*local)(void*, LocalIdentity&){};
    bool (*parent)(void*, Peer&){};
    replacement::SecureRandom random{};
    std::uint64_t (*monotonic)(void*){};
    bool (*sendChallenge)(void*, const Peer&, const std::uint8_t*, std::size_t){};
    bool (*forward)(void*, const Frame&, const Peer&){};
    bool (*apply)(void*, const replacement::Binding&, const replacement::Binding&){};
};

enum class Result {
    Rejected,
    WaitingForAdmission,
    Admitted,
    Forwarded,
    Retry,
};

class Relay {
public:
    Relay(std::uint32_t responseWindowMs, std::uint32_t retryIntervalMs);

    Result receive(const Frame& frame, std::uint64_t nowMs, const Port& port);

private:
    struct Trial {
        replacement::LiveChallenge challenge{};
        replacement::RelayAdmission grant{};
        replacement::ChallengePermit permit{};
        replacement::BootEvidence candidateEvidence{};
        replacement::Binding expectedBaseline{};
        Peer child{};
        Peer parent{};
        Peer local{};
        std::uint64_t startedAtMs{};
        std::uint64_t lastChallengeMs{};
        bool occupied{};
        bool hadAdmission{};
        bool maySeed{};
        bool challengeSent{};
        bool permitForwarded{};
    };

    struct Transit {
        replacement::OperationId operation{};
        replacement::BootEvidence evidence{};
        replacement::AuthorityKey authorityKey{};
        Peer relay{};
        Peer child{};
        Peer parent{};
        Peer local{};
        std::uint64_t startedAtMs{};
        std::uint64_t lastSendMs{};
        std::uint64_t lastReplyMs{};
        bool occupied{};
        bool challengeSent{};
        bool replySent{};
    };

    struct Context {
        replacement::Trust trust{};
        LocalIdentity local{};
        Peer parent{};
    };

    bool live(std::uint64_t startedAtMs, std::uint64_t nowMs) const;
    Result receivePermit(const Frame&, std::uint64_t, const Port&, const Context&);
    Result receiveCatalog(const Frame&, std::uint64_t, const Port&, const Context&);
    Result receiveChallenge(const Frame&, std::uint64_t, const Port&, const Context&);
    Result receiveAdmission(const Frame&, std::uint64_t, const Port&, const Context&);
    Result receiveDecision(const Frame&, std::uint64_t, const Port&, const Context&, bool commit);
    bool sameCandidate(const Frame&, const replacement::BootEvidence&) const;
    bool matchesTrialBinding(const replacement::Binding&) const;
    bool ownBinding(const Port&, replacement::Binding&) const;
    Result ensureAdmittedBinding(const Port&, const Context&, std::uint64_t& nowMs,
                                 replacement::Binding& incumbent);

    std::uint32_t responseWindowMs_{};
    std::uint32_t retryIntervalMs_{};
    Trial trial_{};
    std::array<Transit, 4> transits_{};
};

}  // namespace replacement_relay
