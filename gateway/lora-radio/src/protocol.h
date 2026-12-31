#pragma once

#include <cstddef>

// Límites de transporte del enlace USB según shared/protocol/frame-format.md,
// apartado 11.1. El Pi valida la cabecera y el contenido de cada trama.
namespace protocol {
constexpr std::size_t kMinFrameBytes = 13;
constexpr std::size_t kMaxFrameBytes = 242;
constexpr std::size_t kOffNetworkId = 1;
}  // namespace protocol
