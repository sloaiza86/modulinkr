#include "../../shared/diagnostic_log.h"
// ModuLinkr, driver Modbus RTU sobre RS-485 (implementación)

#include "modbus.h"
#include "raw_wire.h"

#include <cstring>

namespace {

// Modbus RTU permite hasta 125 registros por petición de read.
// Tamaño máx de respuesta normal: 3 (sid+fc+bc) + 2*125 (data) + 2 (crc) = 255 B.
constexpr uint8_t kMaxRegistersPerRequest = 125;
constexpr size_t  kMaxResponseSize        = 260;  // 255 + margen.

// Códigos de función Modbus.
constexpr uint8_t kFuncReadCoils            = 0x01;
constexpr uint8_t kFuncReadDiscreteInputs   = 0x02;
constexpr uint8_t kFuncReadHoldingRegisters = 0x03;
constexpr uint8_t kFuncReadInputRegisters   = 0x04;

// La traza separa la petición, la respuesta y los bytes descartados
// para distinguir los ecos de las respuestas de una consulta anterior.
void diagHex(const char* label, const uint8_t* d, size_t n) {
    char hex[2 * kMaxResponseSize + 1];
    const size_t count = n < kMaxResponseSize ? n : kMaxResponseSize;
    for (size_t i = 0; i < count; ++i) snprintf(hex + 2 * i, 3, "%02X", d[i]);
    hex[2 * count] = '\0';
    diag::log("DEBUG", "node.modbus", "modbus.frame", "kind=%s bytes=%u hex=%s truncated=%s",
              label, static_cast<unsigned>(n), hex, n > count ? "true" : "false");
}

}  // namespace

void ModbusRTU::begin(Stream& uart, uint32_t baudrate,
                      uint32_t response_timeout_ms) {
    uart_ = &uart;
    response_timeout_ms_ = response_timeout_ms;
    gap_ms_ = 0;
    frame_gap_us_ = baudrate > 19200 ? 1750 : baudrate ? (38500000UL + baudrate - 1) / baudrate : 4000;

    // Ventana de purga del cambio de sentido (razonamiento completo en
    // modbus.h): 1.5 tiempos de carácter, con el carácter contado a 11 bits
    // como hace la norma. 1.5 * 11 * 1e6 / baudrate microsegundos, o sea
    // 16500000 / baudrate. Por encima de 19200 el silencio normativo deja
    // de escalar y queda fijo en 1750 us, así que la ventana topa en su
    // mitad en lugar de encogerse indefinidamente.
    purge_us_ = baudrate > 19200 ? 875 : baudrate ? 16500000UL / baudrate : 0;
}

ModbusRTU::Status ModbusRTU::readInputRegisters(uint8_t slave_id, uint16_t address,
                                                uint8_t count, uint16_t* out) {
    return readRegisters(kFuncReadInputRegisters, slave_id, address, count, out);
}

ModbusRTU::Status ModbusRTU::readHoldingRegisters(uint8_t slave_id, uint16_t address,
                                                  uint8_t count, uint16_t* out) {
    return readRegisters(kFuncReadHoldingRegisters, slave_id, address, count, out);
}

ModbusRTU::Status ModbusRTU::readCoils(uint8_t slave_id, uint16_t address,
                                       uint8_t count, uint8_t* out) {
    return readBits(kFuncReadCoils, slave_id, address, count, out);
}

ModbusRTU::Status ModbusRTU::readDiscreteInputs(uint8_t slave_id, uint16_t address,
                                                uint8_t count, uint8_t* out) {
    return readBits(kFuncReadDiscreteInputs, slave_id, address, count, out);
}

ModbusRTU::Status ModbusRTU::writeCoils(uint8_t sid, uint16_t address,
        uint8_t count, const uint8_t* values, bool multiple) {
    if(!values || !count || count>125 || (!multiple && count!=1) ||
       uint32_t(address)+count>65536 || !sid || sid>247) return Status::INVALID_RESPONSE;
    uint8_t req[256]={sid,uint8_t(multiple ? 0x0F : 0x05),uint8_t(address>>8),uint8_t(address)};
    size_t n=6;
    for(uint8_t i=0;i<count;++i) if(values[i]>1) return Status::INVALID_RESPONSE;
    if(multiple) {
        req[5]=count; req[6]=(count+7)/8; n=7+req[6];
        for(uint8_t i=0;i<count;++i) req[7+i/8]|=values[i]<<(i%8);
    } else req[4]=values[0] ? 0xFF : 0;
    const uint16_t crc=crc16(req,n); req[n]=crc; req[n+1]=crc>>8;
    return writeRequest(req,n+2);
}

ModbusRTU::Status ModbusRTU::writeRegisters(uint8_t sid, uint16_t address,
        uint8_t count, const uint16_t* values, bool multiple) {
    if(!values || !count || count>123 || (!multiple && count!=1) ||
       uint32_t(address)+count>65536 || !sid || sid>247) return Status::INVALID_RESPONSE;
    uint8_t req[256]={sid,uint8_t(multiple ? 0x10 : 0x06),uint8_t(address>>8),uint8_t(address)};
    size_t n=6;
    if(multiple) {
        req[5]=count; req[6]=2*count; n=7+2*count;
        for(uint8_t i=0;i<count;++i) { req[7+2*i]=values[i]>>8; req[8+2*i]=values[i]; }
    } else { req[4]=values[0]>>8; req[5]=values[0]; }
    const uint16_t crc=crc16(req,n); req[n]=crc; req[n+1]=crc>>8;
    return writeRequest(req,n+2);
}

ModbusRTU::Status ModbusRTU::writeRequest(const uint8_t* req,size_t length) {
    last_exception_=0;
    if(!uart_) return Status::NOT_INITIALIZED;
    while(uart_->available()) uart_->read();
    uart_->write(req,length); uart_->flush();
    uint8_t purged[4]={}; size_t purged_n=0;
    purgeTurnaround(purged,sizeof(purged),purged_n);
    uint8_t resp[8]={}; size_t got=readWithTimeout(resp,2);
    // El mismo transceptor puede anteponer bytes espurios a lecturas y escrituras.
    uint8_t skipped=0;
    while(got==2 && (resp[0]!=req[0] || (resp[1]!=req[1] && resp[1]!=(req[1]|0x80))) && skipped<4) {
        resp[0]=resp[1]; got=1+readWithTimeout(resp+1,1); ++skipped; ++resync_total_;
    }
    Status result=Status::OK;
    if(got<2) result=Status::TIMEOUT;
    else if(resp[0]!=req[0] || (resp[1]!=req[1]&&resp[1]!=(req[1]|0x80))) result=Status::INVALID_RESPONSE;
    else {
        const size_t expected=(resp[1]&0x80) ? 5 : 8;
        got+=readWithTimeout(resp+2,expected-2);
        if(got!=expected) result=Status::SHORT_RESPONSE;
        else if(crc16(resp,expected-2)!=(uint16_t(resp[expected-2])|uint16_t(resp[expected-1])<<8)) result=Status::CRC_ERROR;
        else if(resp[1]&0x80) { last_exception_=resp[2]; result=Status::EXCEPTION; }
        else if(memcmp(resp,req,6)!=0) result=Status::INVALID_RESPONSE;
    }
    if(result!=Status::OK || capture_) record(result,req,length,resp,got,purged,purged_n);
    if(trace_==Trace::ALL || (trace_==Trace::ERRORS && result!=Status::OK))
        diag::log(result==Status::OK ? "DEBUG" : "ERROR","node.modbus","modbus.write_result",
                  "slave=%u function=0x%02X status=%s exception=%u",req[0],req[1],statusToString(result),last_exception_);
    return result;
}

ModbusRTU::Status ModbusRTU::exchangeRaw(const uint8_t* req, size_t length,
        uint8_t response[256], uint16_t& received, uint32_t& duration_ms) {
    received = 0; duration_ms = 0; last_exception_ = 0;
    if (!uart_) return Status::NOT_INITIALIZED;
    if (!rawmodbus::validFrame(req, length)) return Status::INVALID_RESPONSE;
    while (uart_->available()) uart_->read();
    delayMicroseconds(frame_gap_us_);
    const uint32_t started = millis();
    const size_t sent = uart_->write(req, length); uart_->flush();
    if (sent != length) { duration_ms = millis() - started; return Status::INVALID_RESPONSE; }
    const uint32_t response_started = millis();
    uint8_t purged[4]; size_t purged_count = 0;
    purgeTurnaround(purged, sizeof(purged), purged_count);
    uint32_t last_byte = micros(); bool overflow = false;
    // El plazo espera el primer byte. Una trama en curso puede durar más
    // que el plazo a baja velocidad y se acota por el silencio y el tamaño.
    while (received || millis() - response_started < response_timeout_ms_) {
        while (uart_->available()) {
            const int value = uart_->read(); if (value < 0) break;
            if (received == 256) {
                overflow = true;
                break;
            }
            response[received++] = static_cast<uint8_t>(value);
            last_byte = micros();
        }
        if (overflow || (received && micros() - last_byte >= frame_gap_us_)) break;
        delay(1);
    }
    duration_ms = millis() - started;
    Status result = Status::OK;
    if (!received) result = Status::TIMEOUT;
    else if (overflow) result = Status::INVALID_RESPONSE;
    else if (received < 4) result = Status::SHORT_RESPONSE;
    else if (crc16(response, received - 2) != rawmodbus::u16(response + received - 2)) result = Status::CRC_ERROR;
    else if (response[0] != req[0] || (response[1] != req[1] && response[1] != (req[1] | 0x80))) result = Status::INVALID_RESPONSE;
    else if (response[1] & 0x80) {
        if (received != 5) result = Status::INVALID_RESPONSE;
        else { last_exception_ = response[2]; result = Status::EXCEPTION; }
    } else if (req[1] <= 4) {
        const uint16_t count = uint16_t(req[4]) << 8 | req[5];
        const size_t bytes = req[1] < 3 ? (count + 7) / 8 : 2 * count;
        if (received != bytes + 5 || response[2] != bytes) result = Status::INVALID_RESPONSE;
    } else if (req[1] == 5 || req[1] == 6 || req[1] == 15 || req[1] == 16) {
        if (received != 8 || memcmp(response, req, 6)) result = Status::INVALID_RESPONSE;
    }
    diag::log(result == Status::OK ? "DEBUG" : "WARNING", "node.modbus", "modbus.raw_result",
              "slave=%u function=0x%02X request_bytes=%u response_bytes=%u status=%s duration_ms=%lu",
              req[0], req[1], static_cast<unsigned>(length), received, statusToString(result), static_cast<unsigned long>(duration_ms));
    return result;
}

void ModbusRTU::record(Status st, const uint8_t* req, size_t req_len,
                       const uint8_t* rx, size_t rx_len,
                       const uint8_t* purged, size_t purged_n) {
    txn_.status    = st;
    txn_.exception = (st == Status::EXCEPTION) ? last_exception_ : 0;
    if (req_len > sizeof(txn_.req)) req_len = sizeof(txn_.req);
    std::memcpy(txn_.req, req, req_len);
    txn_.req_len = static_cast<uint8_t>(req_len);
    if (rx_len > sizeof(txn_.resp)) rx_len = sizeof(txn_.resp);
    std::memcpy(txn_.resp, rx, rx_len);
    txn_.resp_len = static_cast<uint8_t>(rx_len);
    if (purged_n > sizeof(txn_.purged)) purged_n = sizeof(txn_.purged);
    if (purged != nullptr && purged_n > 0) std::memcpy(txn_.purged, purged, purged_n);
    txn_.purged_len   = static_cast<uint8_t>(purged != nullptr ? purged_n : 0);
    txn_.purged_total = purged_total_;
    txn_.resync_total = resync_total_;
}

void ModbusRTU::purgeTurnaround(uint8_t* out, size_t cap, size_t& out_n) {
    out_n = 0;
    if (purge_us_ == 0 || uart_ == nullptr) return;
    uint32_t total = 0;
    const uint32_t t0 = micros();
    for (;;) {
        const bool ready = uart_->available() > 0;
        // El procesador puede retomar la tarea cuando la respuesta ya está en la cola.
        if (micros() - t0 >= purge_us_) break;
        if (!ready) continue;
        const int b = uart_->read();
        if (b < 0) continue;
        if (out_n < cap) out[out_n++] = static_cast<uint8_t>(b);
        total++;
    }
    purged_total_ += total;
}

const char* ModbusRTU::statusToString(Status s) {
    switch (s) {
        case Status::OK:               return "ok";
        case Status::TIMEOUT:          return "timeout";
        case Status::CRC_ERROR:        return "crc_error";
        case Status::EXCEPTION:        return "exception";
        case Status::INVALID_RESPONSE: return "invalid_response";
        case Status::SHORT_RESPONSE:   return "short_response";
        case Status::NOT_INITIALIZED:  return "not_initialized";
        case Status::INVALID_VALUE:    return "invalid_value";
    }
    return "unknown";
}

void ModbusRTU::startRead(uint8_t function_code, uint8_t slave_id,
                          uint16_t address, uint8_t count, ReadStart& start) {
    last_exception_ = 0;
    while (uart_->available()) {
        const int byte = uart_->read();
        if (byte < 0) continue;
        if (start.staleSize < sizeof(start.stale)) {
            start.stale[start.staleSize++] = static_cast<uint8_t>(byte);
        }
        ++start.staleCount;
    }
    if (trace_ == Trace::ALL && start.staleCount) {
        const bool bits = function_code == kFuncReadCoils || function_code == kFuncReadDiscreteInputs;
        diag::log("WARNING", "node.modbus", "modbus.stale_buffer", "bytes=%u stage=%s\n",
                  static_cast<unsigned>(start.staleCount), bits ? "before_bit_request" : "before_request");
        diagHex("stale", start.stale, start.staleSize);
    }

    auto& req = start.request;
    req[0] = slave_id;
    req[1] = function_code;
    req[2] = static_cast<uint8_t>((address >> 8) & 0xFF);
    req[3] = static_cast<uint8_t>(address & 0xFF);
    req[4] = static_cast<uint8_t>((count >> 8) & 0xFF);
    req[5] = static_cast<uint8_t>(count & 0xFF);
    const uint16_t req_crc = crc16(req, 6);
    req[6] = static_cast<uint8_t>(req_crc & 0xFF);       // CRC low byte primero
    req[7] = static_cast<uint8_t>((req_crc >> 8) & 0xFF);

    uart_->write(req, sizeof(req));
    uart_->flush();

    // Al cambiar de sentido, una línea sin polarizar puede aportar bytes
    // espurios. Se aplica la ventana de purga calculada para la velocidad del bus.
    purgeTurnaround(start.purged, sizeof(start.purged), start.purgedSize);
}

ModbusRTU::Status ModbusRTU::readRegisters(uint8_t function_code, uint8_t slave_id,
                                           uint16_t address, uint8_t count,
                                           uint16_t* out) {
    if (uart_ == nullptr) return Status::NOT_INITIALIZED;
    if (count == 0 || count > kMaxRegistersPerRequest || uint32_t(address) + count > 65536) {
        return Status::INVALID_RESPONSE;
    }
    ReadStart start;
    startRead(function_code, slave_id, address, count, start);

    uint8_t resp[kMaxResponseSize];
    auto failRet = [&](Status st, const char* stage, size_t rx_len) -> Status {
        record(st, start.request, sizeof(start.request), resp, rx_len, start.purged, start.purgedSize);
        if (trace_ == Trace::NONE) return st;
        diag::log("ERROR", "node.modbus", "modbus.failed", "reason='%s' slave=0x%02X fn=0x%02X addr=%u count=%u\n", stage, slave_id, function_code, address, count);
        if (trace_ == Trace::ERRORS && start.staleCount > 0) {
            diag::log("WARNING", "node.modbus", "modbus.stale_buffer", "bytes_dropped=%u\n", static_cast<unsigned>(start.staleCount));
            diagHex("stale", start.stale, start.staleSize);
        }
        if (start.purgedSize > 0) diagHex("purged", start.purged, start.purgedSize);
        diagHex("request", start.request, sizeof(start.request));
        diagHex("response", resp, rx_len);
        uint8_t tail[32];
        size_t  tn = 0;
        const uint32_t t0 = millis();
        while (millis() - t0 < 120) {
            while (uart_->available() && tn < sizeof(tail)) {
                const int b = uart_->read();
                if (b >= 0) tail[tn++] = static_cast<uint8_t>(b);
            }
            delay(2);
        }
        if (tn > 0) {
            diagHex("late_tail", tail, tn);
        } else {
            diag::log("DEBUG", "node.modbus", "modbus.late_tail", "bytes=0 wait_ms=120");
        }
        return st;
    };

    // Lee los primeros 3 bytes para discriminar entre respuesta normal o
    // excepción. Una respuesta válida siempre tiene al menos 3 bytes
    // (sid + fc + byte_count o sid + fc | 0x80 + exception_code).
    const size_t got_head = readWithTimeout(resp, 3);
    if (got_head < 3) {
        return failRet(Status::TIMEOUT, "timeout cabecera", got_head);
    }

    // Resincronización de trama: el transceptor auto-dirección puede
    // colar un byte espurio cuando el esclavo toma el bus para responder
    // (capturado en banco el 10-jul-2026: 0xC0 precediendo una respuesta
    // íntegra). Si el primer byte no es el slave esperado, se descarta y
    // se corre la ventana hasta dar con el inicio real de la trama.
    constexpr uint8_t kMaxSyncSkip = 4;
    uint8_t skipped = 0;
    uint8_t skipped_bytes[kMaxSyncSkip] = {0};
    while (resp[0] != slave_id && skipped < kMaxSyncSkip) {
        skipped_bytes[skipped] = resp[0];
        resp[0] = resp[1];
        resp[1] = resp[2];
        if (readWithTimeout(resp + 2, 1) < 1) {
            return failRet(Status::TIMEOUT, "timeout en resincronizacion", 2);
        }
        skipped++;
    }
    if (skipped > 0) {
        resync_total_++;
        if (trace_ == Trace::ALL) {
            // Qué se descartó decide entre las dos causas posibles: si
            // coincide con la cola de la propia petición es eco del
            // transceptor auto-dirección; si no, es ruido de la línea en el
            // cambio de sentido, que se corrige polarizando el bus.
            //
            // Importa más de lo que parece: esta resincronización para en el
            // primer byte que valga slave_id, así que un byte espurio con ese
            // valor la corta antes de tiempo y la trama se malinterpreta. Es
            // la explicación candidata del invalid_response ocasional que
            // quedó pendiente el 10-jul-2026.
            const bool request_echo = std::memcmp(skipped_bytes,
                                         start.request + sizeof(start.request) - skipped,
                                         skipped) == 0;
            diag::log("WARNING", "node.modbus", "modbus.resync", "stray_bytes=%u stage=after_flush reason=%s\n", skipped, request_echo ? "request_echo" : "request_mismatch");
            diagHex("stray", skipped_bytes, skipped);
        }
    }

    if (resp[0] != slave_id) {
        return failRet(Status::INVALID_RESPONSE, "slave inesperado", 3);
    }

    // ¿Excepción? El esclavo pone el bit alto del function code.
    if (resp[1] & 0x80) {
        // Esperamos 2 bytes más (CRC). El byte de excepción ya está en resp[2].
        const size_t got_exc = readWithTimeout(resp + 3, 2);
        if (got_exc < 2) {
            return failRet(Status::TIMEOUT, "timeout excepcion", 3 + got_exc);
        }
        const uint16_t recv_crc = static_cast<uint16_t>(resp[3]) |
                                  (static_cast<uint16_t>(resp[4]) << 8);
        if (crc16(resp, 3) != recv_crc) {
            return failRet(Status::CRC_ERROR, "crc excepcion", 5);
        }
        if (resp[1] != (function_code | 0x80)) {
            return failRet(Status::INVALID_RESPONSE, "unexpected_exception_function", 5);
        }
        last_exception_ = resp[2];
        // Respuesta bien formada pero de fallo: evidencia sin traza serie
        // (el log de sampler ya reporta la excepción).
        record(Status::EXCEPTION, start.request, sizeof(start.request), resp, 5);
        return Status::EXCEPTION;
    }

    // Respuesta normal: validar function code.
    if (resp[1] != function_code) {
        return failRet(Status::INVALID_RESPONSE, "function inesperado", 3);
    }

    // byte_count debe ser 2 * count (registros de 16 bits big-endian).
    const uint8_t byte_count = resp[2];
    if (byte_count != 2 * count) {
        return failRet(Status::INVALID_RESPONSE, "byte_count inesperado", 3);
    }

    // Lee los bytes restantes: byte_count de datos + 2 de CRC.
    const size_t remaining = static_cast<size_t>(byte_count) + 2;
    if (3 + remaining > kMaxResponseSize) {
        // Sanidad: nunca debería pasar dado el límite kMaxRegistersPerRequest.
        record(Status::INVALID_RESPONSE, start.request, sizeof(start.request), resp, 3);
        return Status::INVALID_RESPONSE;
    }
    const size_t got_body = readWithTimeout(resp + 3, remaining);
    if (got_body < remaining) {
        return failRet(Status::TIMEOUT, "timeout datos", 3 + got_body);
    }

    // CRC sobre [sid, fc, byte_count, data...].
    const size_t crc_payload_len = 3 + byte_count;
    const uint16_t recv_crc = static_cast<uint16_t>(resp[crc_payload_len]) |
                              (static_cast<uint16_t>(resp[crc_payload_len + 1]) << 8);
    if (crc16(resp, crc_payload_len) != recv_crc) {
        return failRet(Status::CRC_ERROR, "crc datos", 3 + remaining);
    }

    // Decodifica registros (big-endian → host order).
    for (uint8_t i = 0; i < count; ++i) {
        const size_t off = 3 + 2 * i;
        out[i] = (static_cast<uint16_t>(resp[off]) << 8) |
                 static_cast<uint16_t>(resp[off + 1]);
    }
    // Evidencia de la transacción exitosa (modos "all" del debug, v3.3).
    if (capture_) {
        record(Status::OK, start.request, sizeof(start.request), resp, crc_payload_len + 2,
               start.purged, start.purgedSize);
    }
    if (trace_ == Trace::ALL) {
        diag::log("DEBUG", "node.modbus", "modbus.ok", "slave=0x%02X fn=0x%02X addr=%u count=%u  "
                      "purged=%u purged_total=%lu resyncs=%lu\n", slave_id, function_code, address, count, static_cast<unsigned>(start.purgedSize), static_cast<unsigned long>(purged_total_), static_cast<unsigned long>(resync_total_));
        if (start.purgedSize > 0) diagHex("purged", start.purged, start.purgedSize);
    }
    return Status::OK;
}

ModbusRTU::Status ModbusRTU::readBits(uint8_t function_code, uint8_t slave_id,
                                      uint16_t address, uint8_t count,
                                      uint8_t* out) {
    if (uart_ == nullptr) return Status::NOT_INITIALIZED;
    if (count == 0 || uint32_t(address) + count > 65536) {
        return Status::INVALID_RESPONSE;
    }
    ReadStart start;
    startRead(function_code, slave_id, address, count, start);

    uint8_t resp[kMaxResponseSize];
    auto failRet = [&](Status st, const char* stage, size_t rx_len) -> Status {
        record(st, start.request, sizeof(start.request), resp, rx_len, start.purged, start.purgedSize);
        if (trace_ == Trace::NONE) return st;
        diag::log("ERROR", "node.modbus", "modbus.failed", "reason='%s' type=bits slave=0x%02X fn=0x%02X addr=%u count=%u\n", stage, slave_id, function_code, address, count);
        diagHex("request", start.request, sizeof(start.request));
        diagHex("response", resp, rx_len);
        return st;
    };

    const size_t got_head = readWithTimeout(resp, 3);
    if (got_head < 3) {
        return failRet(Status::TIMEOUT, "timeout cabecera", got_head);
    }

    // Resincronización de trama (byte espurio del transceptor auto-dirección).
    constexpr uint8_t kMaxSyncSkip = 4;
    uint8_t skipped = 0;
    while (resp[0] != slave_id && skipped < kMaxSyncSkip) {
        resp[0] = resp[1];
        resp[1] = resp[2];
        if (readWithTimeout(resp + 2, 1) < 1) {
            return failRet(Status::TIMEOUT, "timeout en resincronizacion", 2);
        }
        skipped++;
    }
    if (resp[0] != slave_id) {
        return failRet(Status::INVALID_RESPONSE, "slave inesperado", 3);
    }

    // Excepción.
    if (resp[1] & 0x80) {
        const size_t got_exc = readWithTimeout(resp + 3, 2);
        if (got_exc < 2) {
            return failRet(Status::TIMEOUT, "timeout excepcion", 3 + got_exc);
        }
        const uint16_t recv_crc = static_cast<uint16_t>(resp[3]) |
                                  (static_cast<uint16_t>(resp[4]) << 8);
        if (crc16(resp, 3) != recv_crc) {
            return failRet(Status::CRC_ERROR, "crc excepcion", 5);
        }
        if (resp[1] != (function_code | 0x80)) {
            return failRet(Status::INVALID_RESPONSE, "unexpected_exception_function", 5);
        }
        last_exception_ = resp[2];
        record(Status::EXCEPTION, start.request, sizeof(start.request), resp, 5);
        return Status::EXCEPTION;
    }

    if (resp[1] != function_code) {
        return failRet(Status::INVALID_RESPONSE, "function inesperado", 3);
    }

    // byte_count = ceil(count / 8).
    const uint8_t expected_bytes = static_cast<uint8_t>((count + 7) / 8);
    const uint8_t byte_count = resp[2];
    if (byte_count != expected_bytes) {
        return failRet(Status::INVALID_RESPONSE, "byte_count inesperado", 3);
    }

    const size_t remaining = static_cast<size_t>(byte_count) + 2;  // datos + CRC
    if (3 + remaining > kMaxResponseSize) {
        record(Status::INVALID_RESPONSE, start.request, sizeof(start.request), resp, 3);
        return Status::INVALID_RESPONSE;
    }
    const size_t got_body = readWithTimeout(resp + 3, remaining);
    if (got_body < remaining) {
        return failRet(Status::TIMEOUT, "timeout datos", 3 + got_body);
    }

    const size_t crc_payload_len = 3 + byte_count;
    const uint16_t recv_crc = static_cast<uint16_t>(resp[crc_payload_len]) |
                              (static_cast<uint16_t>(resp[crc_payload_len + 1]) << 8);
    if (crc16(resp, crc_payload_len) != recv_crc) {
        return failRet(Status::CRC_ERROR, "crc datos", 3 + remaining);
    }

    // Desempaqueta: bit i en el byte i/8, posición i%8 (LSB primero).
    for (uint8_t i = 0; i < count; ++i) {
        const uint8_t byte = resp[3 + (i / 8)];
        out[i] = (byte >> (i % 8)) & 0x01;
    }
    // Evidencia de la transacción exitosa (modos "all" del debug, v3.3).
    if (capture_) {
        record(Status::OK, start.request, sizeof(start.request), resp, crc_payload_len + 2,
               start.purged, start.purgedSize);
    }
    if (trace_ == Trace::ALL) {
        diag::log("DEBUG", "node.modbus", "modbus.ok", "slave=0x%02X fn=0x%02X addr=%u count=%u  "
                      "purged=%u purged_total=%lu resyncs=%lu\n", slave_id, function_code, address, count, static_cast<unsigned>(start.purgedSize), static_cast<unsigned long>(purged_total_), static_cast<unsigned long>(resync_total_));
        if (start.purgedSize > 0) diagHex("purged", start.purged, start.purgedSize);
    }
    return Status::OK;
}

size_t ModbusRTU::readWithTimeout(uint8_t* buf, size_t len) {
    if (uart_ == nullptr) return 0;
    size_t got = 0;
    const uint32_t start = millis();
    while (got < len) {
        if (uart_->available()) {
            const int b = uart_->read();
            if (b >= 0) {
                buf[got++] = static_cast<uint8_t>(b);
            }
        } else if ((millis() - start) >= response_timeout_ms_) {
            break;
        } else {
            // Ceder CPU brevemente para no acaparar el scheduler.
            delay(1);
        }
    }
    return got;
}

uint16_t ModbusRTU::crc16(const uint8_t* data, size_t len) {
    // CRC-16 Modbus: polinomio 0xA001, valor inicial 0xFFFF, sin reflexión.
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < len; ++i) {
        crc ^= static_cast<uint16_t>(data[i]);
        for (uint8_t bit = 0; bit < 8; ++bit) {
            if (crc & 0x0001) {
                crc = (crc >> 1) ^ 0xA001;
            } else {
                crc >>= 1;
            }
        }
    }
    return crc;
}
