// Ejecución RAW persistida antes de acceder al bus compartido.
#pragma once
#include "config.h"
#include "modbus.h"
#include "raw_wire.h"
namespace rawmodbus {
uint32_t signature(const cfg::Config& config);
void begin();
bool lookup(uint32_t id, uint32_t fingerprint, Result& result);
Result execute(const uint8_t* body,size_t length,const cfg::Config& config,ModbusRTU& bus,uint32_t epoch,bool busy);
}
