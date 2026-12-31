#include "gateway_recovery_state.h"

#include <algorithm>
#include <mbedtls/md.h>
#include <mbedtls/platform_util.h>
#include <nvs.h>

#include "gateway_recovery_key.h"
#include "replacement_candidate.h"

namespace gateway_recovery_state {
namespace {

constexpr char kNamespace[] = "ml-gw-rebind";
constexpr char kRecordKey[] = "state-v1";
constexpr std::uint8_t kVersion = 1;
constexpr std::size_t kBindingSize = Uid{}.size() + 4 + OperationId{}.size();
constexpr std::size_t kDigestSize = 32;
constexpr std::size_t kNonceSize = LiveChallenge{}.nonce.size();
constexpr std::size_t kContentSize = 2 + 2 * Uid{}.size() + 2 * (kBindingSize + RadioKey{}.size())
    + RadioKey{}.size() + 4 + 4 + 1 + 8 + kNonceSize;

struct Record {
    State state{};
    RadioKey active_key{};
    RadioKey candidate_key{};
    RadioKey previous_key{};
    std::uint8_t address{};
    std::uint64_t started{};
    std::array<std::uint8_t, kNonceSize> nonce{};

    ~Record() {
        mbedtls_platform_zeroize(active_key.data(), active_key.size());
        mbedtls_platform_zeroize(candidate_key.data(), candidate_key.size());
        mbedtls_platform_zeroize(previous_key.data(), previous_key.size());
    }
};

struct Blob {
    std::array<std::uint8_t, kContentSize + kDigestSize> bytes{};
    ~Blob() { mbedtls_platform_zeroize(bytes.data(), bytes.size()); }
};

template<typename Bytes>
bool present(const Bytes& bytes) {
    return std::any_of(bytes.begin(), bytes.end(), [](std::uint8_t value) { return value != 0; });
}

bool validIdentity(const Identity& identity) {
    return present(identity.deployment) && present(identity.atom);
}

bool validLocal(const Local& local) {
    return validIdentity(local.identity) && present(local.root)
        && local.root != local.identity.atom && local.address > 0 && local.address < 255 && local.boot != 0;
}

bool sameBinding(const Binding& first, const Binding& second) {
    return first.root == second.root && first.generation == second.generation && first.operation == second.operation;
}

bool pending(Phase phase) {
    return phase == Phase::Prepared || phase == Phase::PendingActivation;
}

bool live(std::uint64_t start, std::uint64_t now) {
    return now >= start && now - start < replacement::gateway_recovery::kChallengeLifetimeMs;
}

bool currentChallenge(const Local& local, const LiveChallenge& challenge, std::uint64_t now) {
    return validLocal(local) && local.identity.deployment == challenge.deploymentUid
        && local.identity.atom == challenge.nodeUid && local.address == challenge.nodeId
        && local.boot == challenge.boot && local.root == challenge.previousUid
        && live(challenge.startedAtMs, now);
}

template<typename Bytes>
void writeBytes(std::uint8_t*& cursor, const Bytes& source) {
    cursor = std::copy(source.begin(), source.end(), cursor);
}

template<typename Bytes>
void readBytes(const std::uint8_t*& cursor, Bytes& output) {
    std::copy_n(cursor, output.size(), output.begin());
    cursor += output.size();
}

template<typename Number>
void writeNumber(std::uint8_t*& cursor, Number number) {
    for (std::size_t i = 0; i < sizeof(number); ++i) *cursor++ = static_cast<std::uint8_t>(number >> (8 * i));
}

template<typename Number>
void readNumber(const std::uint8_t*& cursor, Number& number) {
    number = 0;
    for (std::size_t i = 0; i < sizeof(number); ++i) number |= static_cast<Number>(*cursor++) << (8 * i);
}

void writeBinding(std::uint8_t*& cursor, const Binding& binding, const RadioKey& key) {
    writeBytes(cursor, binding.root);
    writeNumber(cursor, binding.generation);
    writeBytes(cursor, binding.operation);
    writeBytes(cursor, key);
}

void readBinding(const std::uint8_t*& cursor, Binding& binding, RadioKey& key) {
    readBytes(cursor, binding.root);
    readNumber(cursor, binding.generation);
    readBytes(cursor, binding.operation);
    readBytes(cursor, key);
}

bool digest(const Blob& blob, std::uint8_t* output) {
    const auto* md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return md && mbedtls_md(md, blob.bytes.data(), kContentSize, output) == 0;
}

bool validRecord(const Identity& identity, const Record& record) {
    const auto& state = record.state;
    const auto& active = state.active;
    const auto& candidate = state.candidate;
    if (!present(active.root) || active.root == identity.atom) return false;
    const bool has_operation = present(active.operation);
    if (active.generation == 0 ? has_operation || state.applied_boot || present(record.previous_key)
                               : !has_operation || !present(record.active_key) || !state.applied_boot) return false;
    if (pending(state.phase)) {
        return present(candidate.root) && candidate.root != active.root && candidate.root != identity.atom
            && candidate.generation > active.generation && present(candidate.operation)
            && candidate.operation != active.operation && present(record.candidate_key)
            && record.candidate_key != record.active_key
            && state.challenge_boot > 0 && state.challenge_boot >= state.applied_boot
            && record.address > 0 && record.address < 255 && present(record.nonce);
    }
    return (state.phase == Phase::ReceiptPending || state.phase == Phase::Complete) && active.generation > 0
        && state.challenge_boot == 0 && sameBinding(candidate, Binding{}) && !present(record.candidate_key)
        && record.address == 0 && record.started == 0 && !present(record.nonce);
}

bool encode(const Identity& identity, const Record& record, Blob& blob) {
    const auto& state = record.state;
    auto* cursor = blob.bytes.data();
    *cursor++ = kVersion;
    *cursor++ = static_cast<std::uint8_t>(state.phase);
    writeBytes(cursor, identity.deployment);
    writeBytes(cursor, identity.atom);
    writeBinding(cursor, state.active, record.active_key);
    writeBinding(cursor, state.candidate, record.candidate_key);
    writeBytes(cursor, record.previous_key);
    writeNumber(cursor, state.challenge_boot);
    writeNumber(cursor, state.applied_boot);
    *cursor++ = record.address;
    writeNumber(cursor, record.started);
    writeBytes(cursor, record.nonce);
    return cursor == blob.bytes.data() + kContentSize && digest(blob, cursor);
}

bool decode(const Identity& identity, const Blob& blob, Record& record) {
    std::array<std::uint8_t, kDigestSize> checksum{};
    if (!digest(blob, checksum.data())
            || !std::equal(checksum.begin(), checksum.end(), blob.bytes.begin() + kContentSize)) return false;
    const auto* cursor = blob.bytes.data();
    if (*cursor++ != kVersion) return false;
    record.state.phase = static_cast<Phase>(*cursor++);
    Identity saved;
    readBytes(cursor, saved.deployment);
    readBytes(cursor, saved.atom);
    if (saved.deployment != identity.deployment || saved.atom != identity.atom) return false;
    readBinding(cursor, record.state.active, record.active_key);
    readBinding(cursor, record.state.candidate, record.candidate_key);
    readBytes(cursor, record.previous_key);
    readNumber(cursor, record.state.challenge_boot);
    readNumber(cursor, record.state.applied_boot);
    record.address = *cursor++;
    readNumber(cursor, record.started);
    readBytes(cursor, record.nonce);
    return validRecord(identity, record);
}

Result read(const Identity& identity, Record& record) {
    if (!validIdentity(identity)) return Result::Rejected;
    nvs_handle_t handle;
    const auto opened = nvs_open(kNamespace, NVS_READONLY, &handle);
    if (opened == ESP_ERR_NVS_NOT_FOUND) return Result::Missing;
    if (opened != ESP_OK) return Result::StorageUnavailable;
    Blob blob;
    auto length = blob.bytes.size();
    const auto result = nvs_get_blob(handle, kRecordKey, blob.bytes.data(), &length);
    nvs_close(handle);
    if (result == ESP_ERR_NVS_NOT_FOUND) return Result::Missing;
    if (result == ESP_ERR_NVS_TYPE_MISMATCH || result == ESP_ERR_NVS_INVALID_LENGTH) return Result::Corrupt;
    if (result != ESP_OK) return Result::StorageUnavailable;
    return length == blob.bytes.size() && decode(identity, blob, record) ? Result::Success : Result::Corrupt;
}

Result write(const Identity& identity, const Record& record) {
    Blob blob;
    if (!validRecord(identity, record) || !encode(identity, record, blob)) return Result::Corrupt;
    nvs_handle_t handle;
    if (nvs_open(kNamespace, NVS_READWRITE, &handle) != ESP_OK) return Result::StorageUnavailable;
    const bool saved = nvs_set_blob(handle, kRecordKey, blob.bytes.data(), blob.bytes.size()) == ESP_OK
        && nvs_commit(handle) == ESP_OK;
    nvs_close(handle);
    if (!saved) return Result::StorageUnavailable;
    Record observed;
    Blob persisted;
    return read(identity, observed) == Result::Success && encode(identity, observed, persisted)
        && blob.bytes == persisted.bytes ? Result::Success : Result::StorageUnavailable;
}

bool matchesCandidate(const Record& record, const LiveChallenge& challenge) {
    const auto& state = record.state;
    return state.candidate.root == challenge.replacementUid && state.candidate.operation == challenge.operationId
        && state.challenge_boot == challenge.boot && state.active.generation == challenge.previousGeneration
        && record.address == challenge.nodeId && record.nonce == challenge.nonce && record.started == challenge.startedAtMs;
}

}

Result load(const Identity& identity, State& state) {
    state = {};
    Record record;
    const auto result = read(identity, record);
    if (result == Result::Success) state = record.state;
    return result;
}

Result prepare(const Local& local, const LiveChallenge& challenge,
               const std::uint8_t* ticket, std::size_t ticket_length,
               const std::uint8_t* envelope, std::size_t envelope_length,
               const RadioKey& current_key,
               replacement::SecureRandom random, std::uint64_t now_ms) {
    if (!currentChallenge(local, challenge, now_ms)) return Result::Rejected;
    Record record;
    const auto loaded = read(local.identity, record);
    if (loaded == Result::Missing) {
        record.state.active.root = local.root;
        record.active_key = current_key;
    } else if (loaded != Result::Success) {
        return loaded;
    }
    auto& state = record.state;
    if (state.active.root != local.root || local.boot < state.applied_boot || record.active_key != current_key
            || state.active.generation != challenge.previousGeneration || state.active.operation == challenge.operationId)
        return Result::Rejected;
    const bool has_candidate = pending(state.phase);
    if (state.phase == Phase::ReceiptPending || (has_candidate && state.challenge_boot > local.boot))
        return Result::Conflict;
    const bool same_live = has_candidate && state.challenge_boot == local.boot && live(record.started, now_ms);
    if (same_live && !matchesCandidate(record, challenge)) return Result::Conflict;

    replacement::AuthorityKey authority{};
    Record proposed;
    std::uint32_t generation = 0;
    if (!replacement::readReplacementAuthority(local.identity.deployment, authority)
            || !gateway_recovery_key::open(local.identity.atom, ticket, ticket_length, envelope, envelope_length,
                authority, challenge, random, now_ms, proposed.candidate_key, generation)
            || !present(proposed.candidate_key) || proposed.candidate_key == current_key) return Result::Rejected;
    if (same_live) {
        return state.candidate.generation == generation && record.candidate_key == proposed.candidate_key
            ? Result::Success : Result::Conflict;
    }
    proposed.state = state;
    proposed.state.phase = Phase::Prepared;
    proposed.state.candidate.root = challenge.replacementUid;
    proposed.state.candidate.generation = generation;
    proposed.state.candidate.operation = challenge.operationId;
    proposed.state.challenge_boot = challenge.boot;
    proposed.active_key = record.active_key;
    proposed.previous_key = record.previous_key;
    proposed.address = challenge.nodeId;
    proposed.started = challenge.startedAtMs;
    proposed.nonce = challenge.nonce;
    return write(local.identity, proposed);
}

Result confirm(const Local& local, const LiveChallenge& challenge, std::uint64_t now_ms) {
    if (!currentChallenge(local, challenge, now_ms)) return Result::Rejected;
    Record record;
    const auto loaded = read(local.identity, record);
    if (loaded != Result::Success) return loaded;
    if (!pending(record.state.phase) || record.state.active.root != local.root
            || !matchesCandidate(record, challenge)) return Result::Rejected;
    if (record.state.phase == Phase::PendingActivation) return Result::Success;
    record.state.phase = Phase::PendingActivation;
    return write(local.identity, record);
}

Result readRadioKey(const Identity& identity, const Binding& binding, RadioKey& key) {
    key.fill(0);
    Record record;
    const auto loaded = read(identity, record);
    if (loaded != Result::Success) return loaded;
    if (sameBinding(record.state.active, binding)) {
        key = record.active_key;
        return Result::Success;
    }
    if (record.state.phase == Phase::PendingActivation && sameBinding(record.state.candidate, binding)) {
        key = record.candidate_key;
        return Result::Success;
    }
    return Result::Rejected;
}

Result readPreviousRadioKey(const Identity& identity, const Binding& applied, RadioKey& key) {
    key.fill(0);
    Record record;
    const auto loaded = read(identity, record);
    if (loaded != Result::Success) return loaded;
    const auto& state = record.state;
    if ((state.phase != Phase::ReceiptPending && state.phase != Phase::Complete) ||
            !sameBinding(state.active, applied)) return Result::Rejected;
    key = record.previous_key;
    return Result::Success;
}

Result reconcileBoot(const Local& local, const RadioKey& effective_key, bool may_activate, Uid& root) {
    root = {};
    if (!validLocal(local)) return Result::Rejected;
    Record record;
    const auto loaded = read(local.identity, record);
    if (loaded != Result::Success) return loaded;
    const auto& state = record.state;
    if (local.boot < state.applied_boot) return Result::Rejected;
    if (record.active_key == effective_key) {
        root = state.active.root;
        return Result::Success;
    }
    if (!may_activate || state.phase != Phase::PendingActivation || record.candidate_key != effective_key) {
        return Result::Rejected;
    }
    Local applied = local;
    applied.root = state.candidate.root;
    const auto result = markApplied(applied, state.candidate, effective_key);
    if (result == Result::Success) root = applied.root;
    return result;
}

Result markApplied(const Local& local, const Binding& binding, const RadioKey& effective_key) {
    if (!validLocal(local) || local.root != binding.root) return Result::Rejected;
    Record record;
    const auto loaded = read(local.identity, record);
    if (loaded != Result::Success) return loaded;
    auto& state = record.state;
    if (state.phase == Phase::ReceiptPending || state.phase == Phase::Complete) {
        return sameBinding(state.active, binding) && local.boot >= state.applied_boot && record.active_key == effective_key
            ? Result::Success : Result::Rejected;
    }
    if (state.phase != Phase::PendingActivation || !sameBinding(state.candidate, binding) || local.address != record.address
            || local.boot <= state.challenge_boot || record.candidate_key != effective_key) return Result::Rejected;
    state.active = state.candidate;
    record.previous_key = record.active_key;
    record.active_key = record.candidate_key;
    state.candidate = {};
    mbedtls_platform_zeroize(record.candidate_key.data(), record.candidate_key.size());
    state.phase = Phase::ReceiptPending;
    state.applied_boot = local.boot;
    state.challenge_boot = 0;
    record.address = 0;
    record.started = 0;
    record.nonce.fill(0);
    return write(local.identity, record);
}

Result acknowledge(const Local& local, const Binding& binding, std::uint32_t applied_boot) {
    if (!validLocal(local) || local.root != binding.root || local.boot < applied_boot) return Result::Rejected;
    Record record;
    const auto loaded = read(local.identity, record);
    if (loaded != Result::Success) return loaded;
    auto& state = record.state;
    if (!sameBinding(state.active, binding) || state.applied_boot != applied_boot) return Result::Rejected;
    if (state.phase == Phase::Complete) return Result::Success;
    if (state.phase != Phase::ReceiptPending) return Result::Rejected;
    state.phase = Phase::Complete;
    return write(local.identity, record);
}

}
