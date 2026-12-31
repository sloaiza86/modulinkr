#pragma once

#include "gateway_recovery_ticket.h"

namespace gateway_recovery_state {

using replacement::OperationId;
using replacement::Uid;
using replacement::gateway_recovery::LiveChallenge;
using replacement::gateway_recovery::RadioKey;

struct Identity {
    Uid deployment{};
    Uid atom{};
};

struct Local {
    Identity identity{};
    Uid root{};
    std::uint8_t address{};
    std::uint32_t boot{};
};

struct Binding {
    Uid root{};
    std::uint32_t generation{};
    OperationId operation{};
};

enum class Phase : std::uint8_t { None, Prepared, PendingActivation, ReceiptPending, Complete };
enum class Result { Success, Missing, Rejected, Conflict, Corrupt, StorageUnavailable };

struct State {
    Phase phase{};
    Binding active{};
    Binding candidate{};
    std::uint32_t challenge_boot{};
    std::uint32_t applied_boot{};
};

Result load(const Identity& identity, State& state);

// Las transiciones se ejecutan desde el propietario del bucle de radio.
Result prepare(const Local& local, const LiveChallenge& challenge,
               const std::uint8_t* ticket, std::size_t ticket_length,
               const std::uint8_t* envelope, std::size_t envelope_length,
               const RadioKey& current_key,
               replacement::SecureRandom random, std::uint64_t now_ms);
Result confirm(const Local& local, const LiveChallenge& challenge, std::uint64_t now_ms);
Result readRadioKey(const Identity& identity, const Binding& binding, RadioKey& key);
// La clave anterior solo permite recibir invitaciones de recuperación de este relevo.
Result readPreviousRadioKey(const Identity& identity, const Binding& applied, RadioKey& key);

Result reconcileBoot(const Local& local, const RadioKey& effective_key, bool may_activate, Uid& root);

// El arranque acredita la raíz y la clave efectivas tras validar la configuración persistente.
Result markApplied(const Local& local, const Binding& binding, const RadioKey& effective_key);
// Solo se llama tras autenticar el acuse de esta operación y su sesión de aplicación.
Result acknowledge(const Local& local, const Binding& binding, std::uint32_t applied_boot);

}
