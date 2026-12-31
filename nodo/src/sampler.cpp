#include "../../shared/diagnostic_log.h"
// ModuLinkr, motor de muestreo Modbus (implementación)

#include "sampler.h"

#include <cmath>
#include <cstring>

void Sampler::begin(ModbusRTU* bus, const cfg::Config* config) {
    bus_ = bus;
    cfg_ = config;

    // Debug Modbus (v3.3): la captura de evidencia en el camino feliz solo
    // se enciende en los modos "all"; en "errors" basta la del camino de
    // error, que el driver registra siempre.
    dbg_mode_ = cfg_->modbus_debug;
    if (bus_ != nullptr) {
        bus_->enableCapture(cfg::mbDebugAll(dbg_mode_));

        // El mismo modo gobierna la traza por consola del driver (v3.4).
        // Antes la gobernaba una constante de compilación, así que la
        // consola escupía diagnóstico aunque el config dijera `off`.
        ModbusRTU::Trace t = ModbusRTU::Trace::NONE;
        if (cfg::mbDebugAll(dbg_mode_))          t = ModbusRTU::Trace::ALL;
        else if (cfg::mbDebugEnabled(dbg_mode_)) t = ModbusRTU::Trace::ERRORS;
        bus_->setTrace(t);
    }

    // Precalcula los grupos: reads contiguos (misma función, dirección
    // consecutiva contando el ancho en registros del anterior) colapsan
    // en una sola transacción.
    n_groups_ = 0;
    next_group_ = 0;
    cycle_failed_ = false;
    for (uint8_t d = 0; d < cfg_->n_devices; ++d) {
        const cfg::DeviceDef& dev = cfg_->devices[d];

        for (uint8_t r = 0; r < dev.n_reads; ++r) {
            const cfg::ReadDef& rd = dev.reads[r];
            const uint8_t regs = cfg::typeRegisters(rd.type);

            Group* g = n_groups_ > 0 ? &groups_[n_groups_ - 1] : nullptr;
            // En modo INDIVIDUAL nunca se fusionan lecturas: cada read sale
            // en su propia transacción (v2.3).
            const bool contiguous =
                dev.read_mode == cfg::ReadMode::GROUPED &&
                g != nullptr &&
                g->dev == d &&
                g->function == rd.function &&
                static_cast<uint32_t>(g->address) + g->n_regs == rd.address;

            if (contiguous) {
                g->n_reads++;
                g->n_regs = static_cast<uint8_t>(g->n_regs + regs);
            } else {
                Group& ng = groups_[n_groups_++];
                ng.dev        = d;
                ng.first_read = r;
                ng.n_reads    = 1;
                ng.address    = rd.address;
                ng.n_regs     = regs;
                ng.function   = rd.function;
            }
        }
    }

}

uint8_t Sampler::globalIndex(uint8_t d, uint8_t r) const {
    uint8_t idx = 0;
    for (uint8_t i = 0; i < d; ++i) idx += cfg_->devices[i].n_reads;
    return idx + r;
}

uint32_t Sampler::assemble32(uint16_t reg0, uint16_t reg1, cfg::ByteOrder order) {
    // Los registros llegan del driver como uint16 ya en host order; el
    // orden lógico ABCD se refiere a los bytes en el bus (A = MSB del
    // valor). reg0 es el primer registro leído, reg1 el segundo.
    const uint8_t b0 = reg0 >> 8, b1 = reg0 & 0xFF;   // bytes del registro 0
    const uint8_t b2 = reg1 >> 8, b3 = reg1 & 0xFF;   // bytes del registro 1
    uint8_t A, B, C, D;
    switch (order) {
        case cfg::ByteOrder::ABCD: A = b0; B = b1; C = b2; D = b3; break;
        case cfg::ByteOrder::BADC: A = b1; B = b0; C = b3; D = b2; break;
        case cfg::ByteOrder::CDAB: A = b2; B = b3; C = b0; D = b1; break;
        case cfg::ByteOrder::DCBA: A = b3; B = b2; C = b1; D = b0; break;
        default:                   A = b0; B = b1; C = b2; D = b3; break;
    }
    return (static_cast<uint32_t>(A) << 24) | (static_cast<uint32_t>(B) << 16) |
           (static_cast<uint32_t>(C) << 8)  | static_cast<uint32_t>(D);
}

float Sampler::convert(const cfg::ReadDef& rd, const uint16_t* regs) {
    // Interpretación del crudo según type (§5.6) y conversión a unidad
    // real (value = raw x scale + offset, §5.3).
    float raw;
    switch (rd.type) {
        case cfg::ValType::U16:
            raw = static_cast<float>(regs[0]);
            break;
        case cfg::ValType::I16:
            raw = static_cast<float>(static_cast<int16_t>(regs[0]));
            break;
        case cfg::ValType::U32:
            raw = static_cast<float>(assemble32(regs[0], regs[1], rd.order));
            break;
        case cfg::ValType::I32:
            raw = static_cast<float>(
                static_cast<int32_t>(assemble32(regs[0], regs[1], rd.order)));
            break;
        case cfg::ValType::F32: {
            const uint32_t bits = assemble32(regs[0], regs[1], rd.order);
            float f;
            std::memcpy(&f, &bits, sizeof(f));
            raw = f;
            break;
        }
        default:
            raw = 0.0f;
            break;
    }
    return raw * rd.scale + rd.offset;
}

bool Sampler::readGroup(const Group& g, uint32_t now_ms) {
    const cfg::DeviceDef& dev = cfg_->devices[g.dev];

    // Coils (0x01) y discrete inputs (0x02) devuelven bits; los registros
    // (0x03/0x04) devuelven palabras de 16 bits. En ambos casos el grupo
    // cubre g.n_regs "unidades" contiguas (1 por coil, 1-2 por registro).
    const bool is_bits = (g.function == 0x01 || g.function == 0x02);

    uint16_t regs[cfg::kMaxReadsPerDev * 2];
    uint8_t  bits[cfg::kMaxReadsPerDev];
    ModbusRTU::Status st;
    if (g.function == 0x01) {
        st = bus_->readCoils(dev.slave_id, g.address, g.n_regs, bits);
    } else if (g.function == 0x02) {
        st = bus_->readDiscreteInputs(dev.slave_id, g.address, g.n_regs, bits);
    } else if (g.function == 0x04) {
        st = bus_->readInputRegisters(dev.slave_id, g.address, g.n_regs, regs);
    } else {
        st = bus_->readHoldingRegisters(dev.slave_id, g.address, g.n_regs, regs);
    }
    if (st != ModbusRTU::Status::OK) {
        err_count_++;
        // v3.2: byte de estado para los miembros del grupo (nibble bajo
        // estado, nibble alto código de excepción, frame-format.md §3.1).
        const uint8_t exc = (st == ModbusRTU::Status::EXCEPTION)
                                ? bus_->lastException() : 0;
        const uint8_t status_byte = static_cast<uint8_t>(
            (static_cast<uint8_t>(st) & 0x0F) | ((exc & 0x0F) << 4));
        for (uint8_t m = 0; m < g.n_reads; ++m) {
            slots_[globalIndex(g.dev, g.first_read + m)].status = status_byte;
        }
        diag::log("ERROR", "node.modbus", "modbus.read_failed", "error=%s device=%s group_start=%u count=%u function=0x%02X ok=%lu errors=%lu\n", ModbusRTU::statusToString(st), dev.name, g.address, g.n_regs, g.function, static_cast<unsigned long>(ok_count_), static_cast<unsigned long>(err_count_));
        captureDebug(g.dev, status_byte, true);
        return false;
    }

    // Reparte la ventana leída entre los miembros del grupo.
    uint8_t off = 0;
    for (uint8_t m = 0; m < g.n_reads; ++m) {
        const uint8_t r = g.first_read + m;
        const cfg::ReadDef& rd = dev.reads[r];
        Slot& s = slots_[globalIndex(g.dev, r)];
        const uint16_t bit_value = is_bits ? bits[off] : 0;
        const float value = convert(rd, is_bits ? &bit_value : &regs[off]);
        if (std::isfinite(value)) {
            s.value = value;
            s.fresh_ms = now_ms;
            s.ever_ok = true;
            s.status = 0;
        } else {
            s.status = static_cast<uint8_t>(ModbusRTU::Status::INVALID_VALUE);
        }
        off = static_cast<uint8_t>(off + cfg::typeRegisters(rd.type));
    }
    ok_count_++;
    captureDebug(g.dev, 0x00, false);   // status ok
    return true;
}

void Sampler::captureDebug(uint8_t dev, uint8_t status_byte, bool failed) {
    if (!cfg::mbDebugEnabled(dbg_mode_)) return;
    // En modos "errors" solo interesan los fallos; en "all", todas. La
    // evidencia del grupo la dejó el driver: siempre ante fallo, y en éxito
    // solo con la captura activa (que begin encendió en los modos "all").
    if (!failed && !cfg::mbDebugAll(dbg_mode_)) return;

    const ModbusRTU::FailEvidence& ev = bus_->lastTxn();
    uint8_t idx;
    if (cfg::mbDebugEach(dbg_mode_)) {
        if (dbg_n_ >= cfg::kMaxReadsTotal) return;   // buffer del ciclo lleno
        idx = dbg_n_++;
    } else {
        idx = 0;            // "last": la última candidata pisa a la anterior
        dbg_n_ = 1;
    }
    DebugTxn& d = dbg_[idx];
    d.dev         = dev;
    d.status_byte = status_byte;
    d.req_len  = ev.req_len;
    memcpy(d.req, ev.req, ev.req_len);
    d.resp_len = ev.resp_len;
    memcpy(d.resp, ev.resp, ev.resp_len);
    d.purged_len = ev.purged_len;
    memcpy(d.purged, ev.purged, ev.purged_len);
    d.purged_total = ev.purged_total;
    d.resync_total = ev.resync_total;
}

bool Sampler::pollStep() {
    if (bus_ == nullptr || cfg_ == nullptr || n_groups_ == 0) return true;
    const uint32_t started_ms = millis();
    if (!bus_->readyForTransaction(started_ms)) return false;
    if (!cycleActive()) {
        dbg_n_ = 0;
        cycle_failed_ = false;
    }

    const Group& group = groups_[next_group_];
    const bool ok = readGroup(group, started_ms);
    const uint32_t finished_ms = millis();
    if (!ok) cycle_failed_ = true;
    if (cfg::mbDebugAll(dbg_mode_)) {
        diag::log("DEBUG", "node.modbus", "modbus.sample_group",
                  "group=%u address=%u started_ms=%lu finished_ms=%lu ok=%u",
                  static_cast<unsigned>(next_group_), static_cast<unsigned>(group.address),
                  static_cast<unsigned long>(started_ms), static_cast<unsigned long>(finished_ms),
                  static_cast<unsigned>(ok));
    }
    if (++next_group_ < n_groups_) {
        // Se conserva el intervalo que pide el dispositivo de la siguiente lectura.
        bus_->deferTransaction(finished_ms, cfg_->devices[groups_[next_group_].dev].inter_read_ms);
        return false;
    }
    // La siguiente orden o captura puede llegar antes de que venza la pausa.
    bus_->deferTransaction(finished_ms, cfg_->devices[group.dev].inter_read_ms);
    next_group_ = 0;
    return true;
}

bool Sampler::snapshot(float* out, uint8_t* st_out, uint8_t max_values,
                       uint8_t& n_out, uint32_t now_ms) const {
    n_out = cfg_->total_reads;
    if (n_out == 0 || n_out > max_values) return false;

    uint8_t idx = 0;
    for (uint8_t d = 0; d < cfg_->n_devices; ++d) {
        const cfg::DeviceDef& dev = cfg_->devices[d];
        // Frescura exigida: 2 ciclos de envío (margen para un fallo Modbus
        // puntual) mas un piso para envíos muy rápidos.
        uint32_t max_age = cfg_->send_interval_ms * 2;
        if (max_age < 2000) max_age = 2000;
        for (uint8_t r = 0; r < dev.n_reads; ++r) {
            const Slot& s = slots_[idx];
            const bool fresh = s.ever_ok && (now_ms - s.fresh_ms) <= max_age;
            if (s.status == 0 && fresh) {
                out[idx]    = s.value;
                st_out[idx] = 0;
            } else {
                // Fallo o valor rancio: NaN con su estado. El caso
                // "status == 0 pero rancio" no debería darse (el muestreo
                // precede siempre al snapshot); se reporta como timeout
                // por prudencia, nunca un valor viejo como si fuera actual.
                out[idx]    = NAN;
                st_out[idx] = (s.status != 0)
                                  ? s.status
                                  : static_cast<uint8_t>(ModbusRTU::Status::TIMEOUT);
            }
            idx++;
        }
    }
    return true;
}
