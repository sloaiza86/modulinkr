"""Ejercita el muestreo por pasos y el intervalo del bus con el driver real."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_write_commands import ARDUINO, SRC


HARNESS = r'''
#include <Arduino.h>
#include <cassert>
#include <cmath>
#include <limits>
#include "sampler.h"

uint64_t clock_us = 0;
namespace cfg {
uint8_t typeRegisters(ValType type) {
    return type == ValType::U16 || type == ValType::I16 ? 1 : 2;
}
}

uint16_t crc(const std::vector<uint8_t>& bytes) {
    uint16_t value = 0xFFFF;
    for (auto byte : bytes) {
        value ^= byte;
        for (int bit = 0; bit < 8; ++bit)
            value = value & 1 ? (value >> 1) ^ 0xA001 : value >> 1;
    }
    return value;
}

class TestStream : public Stream {
public:
    std::vector<uint16_t> addresses;
    uint8_t expected_function = 0x03;
    bool slave_two_silent = false;
    bool delay_turnaround_poll = false;
    int available() override {
        if (delay_turnaround_poll && !reply_.empty() && clock_us < ready_) {
            clock_us = ready_;
            delay_turnaround_poll = false;
        }
        return clock_us >= ready_ && position_ < reply_.size();
    }
    int read() override { return available() ? reply_[position_++] : -1; }
    size_t write(const uint8_t* req, size_t length) override {
        assert(length == 8 && req[1] == expected_function);
        const uint16_t expected = crc(std::vector<uint8_t>(req, req + 6));
        assert(req[6] == (expected & 0xff) && req[7] == (expected >> 8));
        const auto address = static_cast<uint16_t>((req[2] << 8) | req[3]);
        addresses.push_back(address);
        reply_.clear();
        position_ = 0;
        ready_ = clock_us + 5000;
        if (req[0] == 2 && slave_two_silent) return length;
        if (req[1] <= 2) {
            assert(req[4] == 0 && req[5] == 9);
            reply_ = {req[0], req[1], 2, 0x85, 0x01};
        } else {
            reply_ = {req[0], req[1], static_cast<uint8_t>(req[5] * 2)};
            for (uint8_t i = 0; i < req[5]; ++i) {
                reply_.push_back(0);
                reply_.push_back(static_cast<uint8_t>(address + i));
            }
        }
        const uint16_t check = crc(reply_);
        reply_.push_back(check);
        reply_.push_back(check >> 8);
        return length;
    }
    void flush() override {}

private:
    std::vector<uint8_t> reply_;
    size_t position_ = 0;
    uint64_t ready_ = 0;
};

int main() {
    cfg::Config config{};
    config.send_interval_ms = 5000;
    config.n_devices = 2;
    config.total_reads = 4;
    auto& first = config.devices[0];
    first.slave_id = 1;
    first.n_reads = 3;
    first.inter_read_ms = 250;
    auto& second = config.devices[1];
    second.slave_id = 2;
    second.n_reads = 1;
    second.inter_read_ms = 5000;
    for (auto& device : config.devices) {
        for (uint8_t i = 0; i < device.n_reads; ++i) {
            device.reads[i].function = 3;
            device.reads[i].type = cfg::ValType::U16;
            device.reads[i].scale = 1;
        }
    }
    first.reads[0].address = 1;
    first.reads[1].address = 2;
    first.reads[2].address = 4;
    second.reads[0].address = 5;

    TestStream stream;
    ModbusRTU driver;
    driver.begin(stream, 9600, 24);
    Sampler sampler;
    sampler.begin(&driver, &config);
    assert(sampler.groupCount() == 3);

    clock_us = uint64_t(0xFFFFFFF0) * 1000;
    driver.deferTransaction(millis(), 30);
    delay(29);
    const auto before = clock_us;
    assert(!sampler.pollStep() && !sampler.cycleActive() && clock_us == before);
    assert(stream.addresses.empty());
    delay(1);
    assert(!sampler.pollStep() && sampler.cycleActive());
    assert(stream.addresses == std::vector<uint16_t>({1}));
    delay(249);
    const auto before_second = clock_us;
    assert(!sampler.pollStep() && clock_us == before_second);
    assert(stream.addresses.size() == 1);
    delay(1);
    assert(!sampler.pollStep() && sampler.cycleActive());
    assert(stream.addresses == std::vector<uint16_t>({1, 4}));
    delay(4999);
    assert(!sampler.pollStep() && stream.addresses.size() == 2);
    delay(1);
    assert(sampler.pollStep() && !sampler.cycleActive() && !sampler.cycleFailed());
    assert(stream.addresses == std::vector<uint16_t>({1, 4, 5}));

    float values[4];
    uint8_t statuses[4], size = 0;
    assert(sampler.snapshot(values, statuses, 4, size, millis()) && size == 4);
    assert(values[0] == 1 && values[1] == 2 && values[2] == 4 && values[3] == 5);
    delay(4999);
    assert(!sampler.pollStep() && !sampler.cycleActive() && stream.addresses.size() == 3);
    delay(1);
    first.inter_read_ms = 0;
    second.inter_read_ms = 0;
    // Un desbordamiento en un registro no invalida los vecinos del grupo.
    first.reads[1].scale = std::numeric_limits<float>::max();
    assert(!sampler.pollStep() && !sampler.pollStep());
    assert(sampler.pollStep() && !sampler.cycleFailed());
    assert(sampler.snapshot(values, statuses, 4, size, millis()) && size == 4);
    assert(std::isnan(values[1]) && statuses[1] == uint8_t(ModbusRTU::Status::INVALID_VALUE));
    assert(values[0] == 1 && values[2] == 4 && values[3] == 5);
    assert(statuses[0] == 0 && statuses[2] == 0 && statuses[3] == 0);
    first.reads[1].scale = 1;
    stream.slave_two_silent = true;
    assert(!sampler.pollStep() && !sampler.pollStep());
    assert(sampler.pollStep() && sampler.cycleFailed() && !sampler.cycleActive());
    assert(sampler.snapshot(values, statuses, 4, size, millis()));
    assert(statuses[0] == 0 && statuses[1] == 0 && values[1] == 2);
    assert(statuses[3] != 0 && std::isnan(values[3]));

    // La dirección posterior a la última posición de Modbus no es cero.
    config.n_devices = 1;
    config.total_reads = 3;
    first.reads[0].address = 65534;
    first.reads[1].address = 65535;
    first.reads[2].address = 0;
    TestStream boundary_stream;
    ModbusRTU boundary_bus;
    boundary_bus.begin(boundary_stream, 9600, 24);
    Sampler boundary_sampler;
    boundary_sampler.begin(&boundary_bus, &config);
    assert(boundary_sampler.groupCount() == 2);
    assert(!boundary_sampler.pollStep() && boundary_sampler.pollStep());
    assert(boundary_stream.addresses == std::vector<uint16_t>({65534, 0}));
    assert(boundary_sampler.snapshot(values, statuses, 4, size, millis()) && size == 3);
    assert(values[0] == 254 && values[1] == 255 && values[2] == 0);

    // Las cuatro funciones comparten la petición y conservan su propia decodificación.
    TestStream reads;
    ModbusRTU bus_reads;
    bus_reads.begin(reads, 9600, 24);
    bus_reads.enableCapture(true);
    uint8_t bits[9] = {};
    const uint8_t expected[] = {1, 0, 1, 0, 0, 0, 0, 1, 1};
    reads.expected_function = 0x01;
    assert(bus_reads.readCoils(4, 0x1234, 9, bits) == ModbusRTU::Status::OK);
    assert(!memcmp(expected, bits, sizeof(bits)) && bus_reads.lastTxn().req[1] == 1);
    memset(bits, 0, sizeof(bits));
    reads.expected_function = 0x02;
    assert(bus_reads.readDiscreteInputs(4, 0x1234, 9, bits) == ModbusRTU::Status::OK);
    assert(!memcmp(expected, bits, sizeof(bits)) && bus_reads.lastTxn().req[1] == 2);
    uint16_t reg = 0;
    reads.expected_function = 0x03;
    assert(bus_reads.readHoldingRegisters(4, 0x1234, 1, &reg) == ModbusRTU::Status::OK);
    assert(reg == 0x34 && bus_reads.lastTxn().req[1] == 3);
    reads.expected_function = 0x04;
    assert(bus_reads.readInputRegisters(4, 0x1235, 1, &reg) == ModbusRTU::Status::OK);
    assert(reg == 0x35 && bus_reads.lastTxn().req[1] == 4);
    assert(bus_reads.readCoils(4, 65535, 2, bits) == ModbusRTU::Status::INVALID_RESPONSE);
    assert(bus_reads.readInputRegisters(4, 0, 126, &reg) == ModbusRTU::Status::INVALID_RESPONSE);
    assert(reads.addresses == std::vector<uint16_t>({0x1234, 0x1234, 0x1234, 0x1235}));

    // La respuesta ya está en la cola al volver de una pausa durante la purga.
    // El segundo inicio cruza el desbordamiento de micros().
    for (const uint64_t start : {uint64_t(0), uint64_t(0xFFFFFF00)}) {
        TestStream delayed_stream;
        delayed_stream.delay_turnaround_poll = true;
        ModbusRTU delayed_bus;
        delayed_bus.begin(delayed_stream, 9600, 24);
        clock_us = start;
        uint16_t result = 0;
        assert(delayed_bus.readHoldingRegisters(80, 52, 1, &result) == ModbusRTU::Status::OK);
        assert(result == 52 && delayed_stream.addresses.size() == 1);
    }
}
'''


class SamplerGapTests(unittest.TestCase):
    def test_cycle_advances_without_waiting_and_keeps_the_configured_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Arduino.h").write_text(ARDUINO)
            (root / "esp_timer.h").write_text(
                "#pragma once\n#include <cstdint>\nextern uint64_t clock_us;\n"
                "inline int64_t esp_timer_get_time(){return clock_us;}\n"
            )
            (root / "sampler_test.cpp").write_text(HARNESS)
            subprocess.run(
                ["c++", "-std=c++17", "-I", tmp, "-I", str(SRC),
                 str(root / "sampler_test.cpp"), str(SRC / "modbus.cpp"),
                 str(SRC / "sampler.cpp"), "-o", str(root / "sampler_test")],
                check=True,
            )
            subprocess.run([str(root / "sampler_test")], check=True)
