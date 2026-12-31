#include "replacement_relay.h"

#include <algorithm>

namespace replacement_relay {
namespace {

using replacement::Binding;
using replacement::BootEvidence;
using replacement::OperationId;
using replacement::Uid;
using replacement_radio::Phase;

bool nonzeroUid(const Uid& uid) {
    return replacement_radio::nonzero(uid.data(), uid.size());
}

bool validPeer(const Peer& peer) {
    return peer.bootId != 0 && nonzeroUid(peer.uid);
}

bool validActive(const Peer& peer) {
    return replacement_radio::activeAddress(peer.address) && validPeer(peer);
}

bool sameBinding(const Binding& first, const Binding& second) {
    return first.origin == second.origin && first.uid == second.uid
        && first.generation == second.generation && first.operationId == second.operationId;
}

bool sameEvidence(const BootEvidence& first, const BootEvidence& second) {
    return first.bootId == second.bootId && first.catalogTag == second.catalogTag && first.nonce == second.nonce;
}

OperationId operationAt(const std::uint8_t* payload) {
    OperationId operation;
    std::copy_n(payload, operation.size(), operation.begin());
    return operation;
}

BootEvidence readEvidence(const Frame& frame, std::size_t nonceOffset) {
    BootEvidence evidence;
    evidence.bootId = frame.origin.bootId;
    evidence.catalogTag = frame.catalogTag;
    std::copy_n(frame.payload + nonceOffset, evidence.nonce.size(), evidence.nonce.begin());
    return evidence;
}

bool during(std::uint64_t time, std::uint64_t duration, std::uint64_t now) {
    return now >= time && now - time < duration;
}

bool downlinkFrom(const Frame& frame, const Peer& parent, const replacement::Trust& trust) {
    return frame.transmitter == parent && frame.origin.address == replacement_radio::kRoot
        && frame.origin.uid == trust.gatewayUid
        && (parent.address != replacement_radio::kRoot || frame.origin == parent);
}

Result forward(const Port& port, const Frame& frame, const Peer& next) {
    return port.forward(port.context, frame, next) ? Result::Forwarded : Result::Retry;
}

}  // namespace

bool Peer::operator==(const Peer& other) const {
    return address == other.address && uid == other.uid && bootId == other.bootId;
}

Relay::Relay(std::uint32_t responseWindowMs, std::uint32_t retryIntervalMs)
    : responseWindowMs_(responseWindowMs), retryIntervalMs_(retryIntervalMs) {}

bool Relay::live(std::uint64_t startedAtMs, std::uint64_t nowMs) const {
    return during(startedAtMs, responseWindowMs_, nowMs);
}

Result Relay::receive(const Frame& frame, std::uint64_t nowMs, const Port& port) {
    Context context;
    if (responseWindowMs_ == 0 || responseWindowMs_ > replacement::kMaxTtl * 1000
            || retryIntervalMs_ == 0 || retryIntervalMs_ >= responseWindowMs_
            || !port.trust || !port.binding || !port.local || !port.parent || !port.random
            || !port.monotonic || !port.sendChallenge || !port.forward || !port.apply
            || !port.trust(port.context, context.trust) || !port.local(port.context, context.local)
            || !port.parent(port.context, context.parent)
            || !validActive(context.local.peer) || !validPeer(context.parent)
            || context.parent.address == replacement_radio::kVirtual
            || context.parent.address == context.local.peer.address
            || (context.parent.address == replacement_radio::kRoot && context.parent.uid != context.trust.gatewayUid)
            || frame.type != replacement_radio::kType
            || frame.hopDestination != context.local.peer.address || frame.ttl == 0 || frame.ttl == 255
            || !validPeer(frame.origin) || !validPeer(frame.transmitter)
            || frame.transmitter.address == context.local.peer.address) return Result::Rejected;

    const auto phase = replacement_radio::decodePayload(frame.payload, frame.length);
    if (replacement_radio::candidateUplink(phase) || phase == Phase::RelayChallenge) {
        if (frame.destination != replacement_radio::kRoot || frame.destinationUid != context.trust.gatewayUid
                || frame.transmitter.address == replacement_radio::kRoot
                || frame.transmitter.address == context.parent.address || frame.ttl <= 1) return Result::Rejected;
    } else if (!downlinkFrom(frame, context.parent, context.trust)) {
        return Result::Rejected;
    }

    switch (phase) {
        case Phase::Permit:
            return receivePermit(frame, nowMs, port, context);
        case Phase::Catalog:
            return receiveCatalog(frame, nowMs, port, context);
        case Phase::RelayChallenge:
            return receiveChallenge(frame, nowMs, port, context);
        case Phase::RelayAdmission:
            return receiveAdmission(frame, nowMs, port, context);
        case Phase::Welcome:
        case Phase::Commit:
            return receiveDecision(frame, nowMs, port, context, phase == Phase::Commit);
        case Phase::Invalid:
            return Result::Rejected;
    }
    return Result::Rejected;
}

bool Relay::sameCandidate(const Frame& frame, const BootEvidence& evidence) const {
    return frame.origin.address == replacement_radio::kVirtual && frame.origin.uid == trial_.permit.claims().candidateUid
        && frame.origin.bootId == evidence.bootId && frame.catalogTag == evidence.catalogTag
        && frame.transmitter == trial_.child;
}

bool Relay::matchesTrialBinding(const Binding& incumbent) const {
    return sameBinding(trial_.expectedBaseline, incumbent)
        || replacement::isAppliedBinding(trial_.permit.claims(), incumbent);
}

bool Relay::ownBinding(const Port& port, Binding& incumbent) const {
    const auto origin = trial_.permit.claims().origin;
    return trial_.occupied && port.binding(port.context, origin, incumbent) == BindingState::Existing
        && matchesTrialBinding(incumbent);
}

Result Relay::ensureAdmittedBinding(const Port& port, const Context& context, std::uint64_t& nowMs,
                                    Binding& incumbent) {
    auto trust = context.trust;
    auto state = port.binding(port.context, trial_.expectedBaseline.origin, incumbent);
    if (state == BindingState::Missing && trial_.maySeed) {
        const auto& expected = trial_.expectedBaseline;
        if (!port.seed || !trial_.grant.allowsCandidateRegistration(trial_.permit.claims(), context.trust,
                                                                      expected, nowMs)) {
            return Result::Rejected;
        }
        if (!port.seed(port.context, expected)) return Result::Retry;
        const auto afterWrite = port.monotonic(port.context);
        if (afterWrite < nowMs || !port.trust(port.context, trust)) return Result::Rejected;
        nowMs = afterWrite;
        state = port.binding(port.context, expected.origin, incumbent);
    }
    if (state != BindingState::Existing || !matchesTrialBinding(incumbent)
            || !trial_.grant.allowsCandidateRegistration(trial_.permit.claims(), trust, incumbent, nowMs)) {
        return Result::Rejected;
    }
    return Result::Admitted;
}

Result Relay::receivePermit(const Frame& frame, std::uint64_t nowMs, const Port& port, const Context& context) {
    using namespace replacement_radio;
    replacement::ChallengePermit permit;
    if (frame.origin.address != kVirtual || frame.origin.uid == context.trust.gatewayUid
            || frame.origin.uid == context.local.peer.uid || frame.length != kPermitBytes + kNonceBytes
            || (frame.transmitter.address == kVirtual
                ? frame.transmitter != frame.origin : frame.transmitter.uid == frame.origin.uid)
            || replacement::verifyChallengePermit(frame.payload, kPermitBytes, context.trust, permit)
                != replacement::VerifyResult::Valid) return Result::Rejected;

    const auto& attempt = permit.claims();
    if (attempt.candidateUid != frame.origin.uid || attempt.origin == context.local.peer.address) {
        return Result::Rejected;
    }
    Binding incumbent;
    const auto state = port.binding(port.context, attempt.origin, incumbent);
    if (state == BindingState::Unavailable || (state == BindingState::Existing && incumbent.origin != attempt.origin)
            || (state == BindingState::Missing && !port.seed)) return Result::Rejected;
    if (state == BindingState::Missing) {
        incumbent.origin = attempt.origin;
        incumbent.uid = attempt.previousUid;
        incumbent.generation = attempt.generation - 1;
    }
    const auto evidence = readEvidence(frame, kPermitBytes);

    if (trial_.occupied && nowMs < trial_.startedAtMs) return Result::Rejected;
    const bool renewal = trial_.occupied && permit.renews(trial_.permit);
    if (renewal && (evidence.bootId < trial_.candidateEvidence.bootId
            || evidence.catalogTag != trial_.candidateEvidence.catalogTag
            || (evidence.bootId == trial_.candidateEvidence.bootId
                && evidence.nonce == trial_.candidateEvidence.nonce))) return Result::Rejected;
    if (trial_.occupied && live(trial_.startedAtMs, nowMs) && !renewal) {
        const auto& previous = trial_.permit.claims();
        if (!sameCandidate(frame, trial_.candidateEvidence)
                || !sameEvidence(evidence, trial_.candidateEvidence)
                || !trial_.permit.matchesTrust(context.trust) || context.parent != trial_.parent
                || context.local.peer != trial_.local
                || !(static_cast<const replacement::AttemptIdentity&>(attempt) == previous)
                || !matchesTrialBinding(incumbent)
                || (state == BindingState::Missing && !trial_.maySeed)
                || attempt.issuedAt != previous.issuedAt || attempt.expiresAt != previous.expiresAt) {
            return Result::Rejected;
        }
    } else {
        if (trial_.occupied && !renewal
                && static_cast<const replacement::AttemptIdentity&>(attempt) == trial_.permit.claims()) {
            return Result::Rejected;
        }
        replacement::LocalBoot local;
        local.bootId = context.local.peer.bootId;
        local.catalogTag = context.local.catalogTag;
        if (!replacement::beginRelayChallenge(permit, incumbent, local, port.random, nowMs, responseWindowMs_,
                                              trial_.challenge)) return Result::Rejected;
        trial_.permit = permit;
        trial_.candidateEvidence = evidence;
        trial_.expectedBaseline = incumbent;
        trial_.child = frame.transmitter;
        trial_.parent = context.parent;
        trial_.local = context.local.peer;
        trial_.startedAtMs = nowMs;
        trial_.lastChallengeMs = nowMs;
        trial_.occupied = true;
        trial_.hadAdmission = false;
        trial_.maySeed = state == BindingState::Missing;
        trial_.challengeSent = false;
        trial_.permitForwarded = false;
        trial_.grant = replacement::RelayAdmission{};
    }

    if (trial_.hadAdmission) {
        const auto baseline = ensureAdmittedBinding(port, context, nowMs, incumbent);
        if (baseline != Result::Admitted) return baseline;
        if (!trial_.grant.observeCandidate(attempt, context.trust, incumbent, evidence, nowMs)) {
            return Result::Rejected;
        }
        const auto result = forward(port, frame, trial_.parent);
        if (result == Result::Forwarded) trial_.permitForwarded = true;
        return result;
    }

    if (trial_.challengeSent && during(trial_.lastChallengeMs, retryIntervalMs_, nowMs)) {
        return Result::WaitingForAdmission;
    }
    std::uint8_t challenge[kRelayChallengeBytes] = {kVersion, static_cast<std::uint8_t>(Phase::RelayChallenge)};
    std::copy(attempt.operationId.begin(), attempt.operationId.end(), challenge + 2);
    const auto& nonce = trial_.challenge.evidence().nonce;
    std::copy(nonce.begin(), nonce.end(), challenge + 2 + nonce.size());
    if (!port.sendChallenge(port.context, trial_.parent, challenge, sizeof(challenge))) return Result::Retry;
    trial_.lastChallengeMs = nowMs;
    trial_.challengeSent = true;
    return Result::WaitingForAdmission;
}

Result Relay::receiveCatalog(const Frame& frame, std::uint64_t nowMs, const Port& port, const Context& context) {
    Binding incumbent;
    if (!trial_.permitForwarded || !trial_.hadAdmission || !live(trial_.startedAtMs, nowMs)
            || context.parent != trial_.parent || context.local.peer != trial_.local
            || !sameCandidate(frame, trial_.candidateEvidence)
            || operationAt(frame.payload + 2) != trial_.permit.claims().operationId
            || !ownBinding(port, incumbent)
            || !trial_.grant.allowsCandidateRegistration(trial_.permit.claims(), context.trust, incumbent, nowMs)) {
        return Result::Rejected;
    }
    return forward(port, frame, trial_.parent);
}

Result Relay::receiveChallenge(const Frame& frame, std::uint64_t nowMs, const Port& port, const Context& context) {
    if (!validActive(frame.origin) || !validActive(frame.transmitter)
            || frame.origin.address == context.local.peer.address || frame.origin.address == context.parent.address
            || (frame.origin.address == frame.transmitter.address
                ? frame.origin != frame.transmitter : frame.origin.uid == frame.transmitter.uid)) return Result::Rejected;
    const auto operation = operationAt(frame.payload + 2);
    const auto evidence = readEvidence(frame, 2 + operation.size());
    Transit* freeSlot = nullptr;
    unsigned existing = 0;
    for (auto& transit : transits_) {
        if (transit.occupied && nowMs < transit.startedAtMs) return Result::Rejected;
        if (!transit.occupied || !live(transit.startedAtMs, nowMs)) {
            if (!freeSlot) freeSlot = &transit;
            continue;
        }
        if (transit.operation != operation || transit.relay.address != frame.origin.address) continue;
        if (transit.relay != frame.origin || transit.child != frame.transmitter
                || transit.parent != context.parent || transit.local != context.local.peer
                || transit.authorityKey != context.trust.authorityKey) return Result::Rejected;
        if (!sameEvidence(transit.evidence, evidence)) {
            // Una nueva respuesta firmada puede llegar mientras la ruta anterior sigue en memoria.
            ++existing;
            continue;
        }
        if (transit.challengeSent && during(transit.lastSendMs, retryIntervalMs_, nowMs)) {
            return Result::WaitingForAdmission;
        }
        freeSlot = &transit;
        break;
    }
    if (!freeSlot || (existing >= 2 && (!freeSlot->occupied || !live(freeSlot->startedAtMs, nowMs)))) {
        return Result::Rejected;
    }
    if (!freeSlot->occupied || !live(freeSlot->startedAtMs, nowMs)) {
        freeSlot->operation = operation;
        freeSlot->evidence = evidence;
        freeSlot->authorityKey = context.trust.authorityKey;
        freeSlot->relay = frame.origin;
        freeSlot->child = frame.transmitter;
        freeSlot->parent = context.parent;
        freeSlot->local = context.local.peer;
        freeSlot->startedAtMs = nowMs;
        freeSlot->occupied = true;
        freeSlot->challengeSent = false;
        freeSlot->replySent = false;
    }
    const auto result = forward(port, frame, freeSlot->parent);
    if (result == Result::Forwarded) {
        freeSlot->challengeSent = true;
        freeSlot->lastSendMs = nowMs;
    }
    return result;
}

Result Relay::receiveAdmission(const Frame& frame, std::uint64_t nowMs, const Port& port, const Context& context) {
    if (frame.destination == context.local.peer.address) {
        if (frame.destinationUid != context.local.peer.uid || !trial_.challengeSent || !trial_.occupied
                || !live(trial_.startedAtMs, nowMs) || trial_.parent != context.parent
                || trial_.local != context.local.peer) return Result::Rejected;
        Binding incumbent;
        const auto state = port.binding(port.context, trial_.expectedBaseline.origin, incumbent);
        if (state == BindingState::Unavailable
                || (state == BindingState::Missing && !trial_.maySeed)
                || (state == BindingState::Existing && !sameBinding(trial_.expectedBaseline, incumbent))
                || !replacement::authorizeRelayAdmission(frame.payload, frame.length, context.trust,
                    trial_.expectedBaseline, nowMs, trial_.challenge, trial_.grant)) return Result::Rejected;
        trial_.hadAdmission = true;
        return ensureAdmittedBinding(port, context, nowMs, incumbent);
    }

    if (frame.ttl <= 1 || !replacement_radio::activeAddress(frame.destination) || !nonzeroUid(frame.destinationUid)) {
        return Result::Rejected;
    }
    // El identificador de operación se usa para seleccionar una ruta acotada.
    // La autorización de tránsito aún depende de verificar la firma y el desafío.
    const auto operation = operationAt(frame.payload + 27);
    for (auto& transit : transits_) {
        if (!transit.occupied || !transit.challengeSent || !live(transit.startedAtMs, nowMs)
                || transit.relay.address != frame.destination || transit.relay.uid != frame.destinationUid
                || transit.operation != operation || transit.parent != context.parent
                || transit.local != context.local.peer || transit.authorityKey != context.trust.authorityKey) continue;
        if (!replacement::verifyTransitRelayAdmission(frame.payload, frame.length, context.trust,
                                                       transit.operation, transit.evidence)) continue;
        if (transit.replySent && during(transit.lastReplyMs, retryIntervalMs_, nowMs)) {
            return Result::WaitingForAdmission;
        }
        const auto result = forward(port, frame, transit.child);
        if (result == Result::Forwarded) {
            transit.replySent = true;
            transit.lastReplyMs = nowMs;
        }
        return result;
    }
    return Result::Rejected;
}

Result Relay::receiveDecision(const Frame& frame, std::uint64_t nowMs, const Port& port, const Context& context,
                              bool commit) {
    Binding current;
    if (!trial_.permitForwarded || !trial_.hadAdmission || !live(trial_.startedAtMs, nowMs)
            || trial_.parent != context.parent || trial_.local != context.local.peer || frame.ttl <= 1
            || frame.destination != replacement_radio::kVirtual || nonzeroUid(frame.destinationUid)
            || !ownBinding(port, current)) return Result::Rejected;
    if (!commit) {
        if (!trial_.grant.allowsWelcome(frame.payload, frame.length, context.trust, current, nowMs)) {
            return Result::Rejected;
        }
        return forward(port, frame, trial_.child);
    }

    Binding next;
    const auto result = trial_.grant.authorizeCommit(frame.payload, frame.length, context.trust, current,
                                                    nowMs, next);
    if (result == replacement::CommitResult::Apply) {
        if (!port.apply(port.context, current, next)) return Result::Retry;
        Binding persisted;
        if (!ownBinding(port, persisted) || !sameBinding(next, persisted)) return Result::Retry;
        const auto currentTime = port.monotonic(port.context);
        replacement::Trust currentTrust;
        Binding unused;
        if (currentTime < nowMs || !port.trust(port.context, currentTrust)
                || trial_.grant.authorizeCommit(frame.payload, frame.length, currentTrust, persisted, currentTime,
                                                unused) != replacement::CommitResult::AlreadyApplied) {
            return Result::Rejected;
        }
    } else if (result != replacement::CommitResult::AlreadyApplied) {
        return Result::Rejected;
    }
    return forward(port, frame, trial_.child);
}

}  // namespace replacement_relay
