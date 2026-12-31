// ModuLinkr, reloj de captura del nodo
//
// El reloj conserva la hora de captura al variar la demora de la radio.
// La reserva de sesión en device_identity protege las correcciones reales
// que sitúan una muestra antes de la anterior.

#pragma once

#include <Arduino.h>

namespace nodeclock {

// Inicializa el reloj. Llamar una vez en setup().
void begin();

// Fija el reloj: epoch corresponde a "ahora" (al millis() actual).
void sync(uint32_t epoch_now_s);

// Acepta una referencia de respaldo mientras el reloj siga sin hora.
void syncIfUnset(uint32_t epoch_now_s);

// Las marcas del gateway comparten secuencia entre WELCOME y BEACON.
bool syncGateway(uint32_t source_epoch, uint32_t source_boot, uint16_t seq);

// true desde la primera sincronización por cualquier fuente.
bool synced();

// Epoch Unix UTC actual, en segundos. 0 si nunca se sincronizó.
uint32_t epochNow();

// Epoch correspondiente a un millis() dado (0 si sin sincronía). Vale
// también para instantes ANTERIORES a la sincronía: el offset aplica a
// todo el eje millis desde el boot (timestampado retroactivo de muestras
// encoladas, batch-format.md §6).
uint32_t epochAt(uint32_t ms);

}  // namespace nodeclock
