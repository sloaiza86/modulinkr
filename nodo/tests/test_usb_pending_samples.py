"""Prueba el guardado de telemetría en los comandos USB que reinician el Atom."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_route_trace import FS, SRC


HARNESS = r'''
#include <Arduino.h>
#include <LittleFS.h>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <new>
#include "outbox.h"
#include "configstore.h"

Outbox outbox;
Outbox& box = outbox;
PendingQueue pending;
const deviceid::Stamp stamp{{1,2,3,4,5,6}, 292, {8,7,6,5,4,3,2,1}};
const uint32_t captured = 1795601614;
const float values[] = {1.25, -3.75};
const uint8_t states[] = {0, 3};
std::string error, reply, profile = "old";
bool valid = true, hash_matches = true, config_writable = true, firmware_map_writable = true;
bool g_configured = true;
uint8_t proposed_origin = 2;
unsigned checkpoints = 0, mutations = 0, restarts = 0;
constexpr size_t kMaxConfigLen = 16384;

void respond(const char* s) { reply = s; }
void respondErr(const char* s) { error = s; }
bool readPayload(uint8_t* p, size_t n) { memset(p, 'a', n); return true; }
bool parseSha256Hex(const char*, uint8_t* out) { memset(out, 0, 32); return true; }
bool sha256(const uint8_t*, size_t, uint8_t* out) { memset(out, hash_matches ? 0 : 1, 32); return true; }
namespace cfg {
struct Config { uint8_t node_id = 2; char deployment_id[33] = {}; };
bool load(const char*, Config& candidate, char* err, size_t len) {
    if (!valid) snprintf(err, len, "invalid configuration");
    candidate.node_id = proposed_origin;
    return valid;
}
}
cfg::Config g_cfg;
struct { bool configured; cfg::Config* config; } g_id{true, &g_cfg};
namespace rak { bool busy() { return false; } bool approved() { return true; } }
namespace fwbcast { bool checkpointForRestart() { return firmware_map_writable; } }
namespace configstore {
ReplacementState replacementState() { return ReplacementState::None; }
bool usbBackupPending() { return false; }
bool usbBackupNeedsRecovery() { return false; }
bool hasConfirmedRemoteBackup() { return false; }
const char* saveHeldReplacement(const char*, size_t, const ReplacementReceipt&) { abort(); }
const UsbReceipt& usbReceipt() { static UsbReceipt r; return r; }
const char* saveCandidate(const char* s, size_t len, const UsbReceipt*, bool& guarded) {
    ++mutations;
    assert(checkpoints);
    guarded = !profile.empty();
    if (!config_writable) return "flash_write_failed";
    profile.assign(s, len);
    return nullptr;
}
bool remove() {
    ++mutations;
    assert(checkpoints);
    if (!config_writable) return false;
    profile.clear();
    return true;
}
}
struct { void flush() {} } Serial;
struct { void restart() { ++restarts; } } ESP;
void delay(unsigned) {}
// USB_SAMPLE_GUARD
const char* g_prepare_samples(uint8_t origin) { ++checkpoints; return prepareConfigSamples(origin); }
// USB_HANDLERS

const char* operation_id = "a123456789abcdefa123456789abcdef";
void command(bool erase, bool tracked = false) {
    error.clear();
    reply.clear();
    if (erase) handleDel();
    else {
        std::string input = "4 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
        if (tracked) input += std::string(" ") + operation_id;
        handlePut(input.c_str());
    }
}
void addPending(uint16_t seq = 22, uint8_t destination = 255) {
    assert(pending.push(seq, values, states, 2, 124, destination, 123, captured, 0, &stamp));
}
void addStored(uint8_t origin, uint16_t seq, const deviceid::Stamp& identity = stamp) {
    assert(box.push(origin, seq, values, states, 2, 123, captured, true, nullptr, 0, 0, &identity));
}
void checkSaved(Outbox& collection) {
    assert(collection.count() == 1);
    const auto* entry = collection.oldest(2);
    assert(entry && entry->origin == 2 && entry->seq == 22 && entry->ts == captured && entry->ts_fixed);
    assert(entry->identity.boot == 292 && !memcmp(entry->identity.uid, stamp.uid, 6));
    assert(!memcmp(entry->identity.catalog, stamp.catalog, 8) && entry->n_values == 2);
    assert(!memcmp(entry->values, values, sizeof(values)) && !memcmp(entry->st, states, sizeof(states)));
}
int main(int argc, char** argv) {
    assert(argc == 3);
    const std::string scenario = argv[1];
    const bool erase = std::string(argv[2]) == "delete";
    deviceid::currentStamp() = stamp;
    if (scenario == "first") {
        g_configured = false;
        profile.clear();
        command(erase);
        assert(error.empty() && restarts == 1 && checkpoints == 1 && write_opens == 0);
        assert(profile == (erase ? "" : "aaaa"));
        return 0;
    }
    box.begin(1);
    if (scenario == "firmware_progress") {
        proposed_origin = 3;
        firmware_map_writable = false;
        command(false, true);
        assert(reply == std::string("CFG:ERR ") + operation_id + " firmware_progress_save_failed");
        assert(!mutations && !restarts && profile == "old");
        firmware_map_writable = true;
        command(false, true);
        assert(reply == std::string("CFG:OK ") + operation_id + " saved");
        assert(mutations == 1 && restarts == 1 && profile == "aaaa");
        return 0;
    }
    if (scenario.rfind("renumber_", 0) == 0) {
        assert(!erase);
        proposed_origin = 3;
        const auto old_origin = g_cfg.node_id;
        const bool foreign_only = scenario == "renumber_foreign";
        const bool unhealthy = scenario == "renumber_unhealthy";
        if (scenario == "renumber_pending") addPending();
        if (scenario == "renumber_stored" || scenario == "renumber_after_delete") addStored(old_origin, 22);
        if (scenario == "renumber_after_delete") { g_configured = false; profile.clear(); }
        if (foreign_only) {
            auto foreign = stamp;
            foreign.uid[0] = 0xAA;
            addStored(9, 22, foreign);
        }
        if (unhealthy) {
            fail_rename = true;
            assert(!box.push(old_origin, 22, values, states, 2, 123, captured, true, nullptr, 0, 0, &stamp));
            assert(!box.storageHealthy());
            fail_rename = false;
        }
        const auto previous = disk.at("/outbox.bin");
        const auto saved = box.count();
        const auto waiting = pending.count();
        const auto previous_profile = profile;
        write_opens = 0;
        command(false, true);
        if (!foreign_only) {
            const char* reason = unhealthy ? "pending_samples_save_failed" : "renumbering_pending_samples";
            assert(reply == std::string("CFG:ERR ") + operation_id + " " + reason);
            assert(!mutations && !restarts && profile == previous_profile);
            command(false);
            assert(error == reason && !mutations && !restarts);
        } else {
            assert(reply == std::string("CFG:OK ") + operation_id + " saved");
            assert(mutations == 1 && restarts == 1 && profile == "aaaa");
        }
        assert(!write_opens && box.count() == saved && pending.count() == waiting);
        assert(disk.at("/outbox.bin") == previous && g_cfg.node_id == old_origin);
        if (scenario == "renumber_pending") {
            uint8_t destination = 0;
            assert(pending.ack(22, destination, 255, 292, captured, stamp.uid));
            command(false, true);
            assert(reply == std::string("CFG:OK ") + operation_id + " saved");
            assert(mutations == 1 && restarts == 1 && !write_opens);
        }
        return 0;
    }
    const auto previous = disk.at("/outbox.bin");
    write_opens = 0;
    addPending();
    if (scenario == "invalid") {
        hash_matches = false;
        command(false);
        assert(error.find("sha256 mismatch") != error.npos && !checkpoints);
        hash_matches = true;
        valid = false;
        command(false);
        assert(!error.empty() && !checkpoints && !mutations && !restarts && !write_opens && pending.count() == 1);
        return 0;
    }
    if (scenario == "capacity") {
        for (uint16_t seq = 0; seq < Outbox::kCapacity - 1; ++seq) addStored(3, seq);
        addPending(23);
        const auto before = disk.at("/outbox.bin");
        write_opens = 0;
        command(erase);
        assert(!error.empty() && !mutations && !restarts && !write_opens);
        assert(box.count() == Outbox::kCapacity - 1 && pending.count() == 2 && disk.at("/outbox.bin") == before);
        return 0;
    }
    if (scenario == "short_write" || scenario == "rename") {
        short_write = scenario == "short_write";
        fail_rename = scenario == "rename";
        command(erase);
        assert(!error.empty() && !mutations && !restarts && profile == "old" && write_opens == 1);
        assert(pending.count() == 1 && box.count() == 0 && disk.at("/outbox.bin") == previous);
        short_write = fail_rename = false;
    } else if (scenario == "duplicate") {
        addStored(2, 22);
        addPending(22, 3);
    } else if (scenario == "multiple") {
        addPending(23);
        addPending(24);
    } else if (scenario == "config_failure") {
        config_writable = false;
        command(erase);
        assert(!error.empty() && !restarts && profile == "old" && write_opens == 1);
        assert(box.count() == 1 && pending.count() == 1 && !box.oldest(2));
        assert(box.at(0) && box.waitingForAck(*box.at(0)));
        command(erase);
        assert(!restarts && pending.count() == 1 && box.count() == 1 && write_opens <= 2);
        uint8_t destination = 0;
        assert(pending.ack(22, destination, 255, 292, captured, stamp.uid));
        assert(!box.waitingForAck(*box.at(0)));
        assert(box.remove(2, 22, 292, captured) && !box.count());
        return 0;
    } else {
        assert(scenario == "queued" || scenario == "emitted");
        if (scenario == "emitted") assert(pending.txResult(22, 255, 292, captured, stamp.uid, stamp.uid, 222, true));
    }
    write_opens = 0;
    command(erase);
    assert(error.empty() && restarts == 1 && write_opens <= 1 && profile == (erase ? "" : "aaaa"));
    deviceid::currentStamp().boot = 293;
    Outbox restarted;
    restarted.begin(700);
    if (scenario == "multiple") {
        assert(restarted.count() == 3);
        assert(restarted.remove(2, 23, 292, captured) && restarted.remove(2, 24, 292, captured));
    }
    checkSaved(restarted);
}
'''


class UsbPendingSampleTests(unittest.TestCase):
    def test_real_usb_commands_and_outbox(self):
        source = (SRC / "commission.cpp").read_text()
        handlers = (source[source.index("bool lowerHex("):source.index("void handleConfigStatus(")]
                    + source[source.index("void handlePut("):source.index("void handleConfigBackup(")])
        main = (SRC / "main.cpp").read_text()
        start = main.index("const char* prepareConfigSamples(uint8_t proposed_origin) {")
        guard = main[start:main.index("const char* applyGatewayRecoveryConfiguration(", start)]
        fs = FS.replace("inline bool short_write=false;", """
inline bool short_write=false, fail_rename=false;
inline unsigned write_opens=0;""").replace(
            "return File(name,", "if (*mode == 'w') ++write_opens; return File(name,"
        ).replace("disk[b]=disk[a];", "if (fail_rename) return false; disk[b]=disk[a];")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Arduino.h").write_text("#pragma once\n#include <cstdint>\n#include <cstddef>\n")
            (root / "LittleFS.h").write_text(fs)
            (root / "test.cpp").write_text(HARNESS.replace("// USB_HANDLERS", handlers).replace("// USB_SAMPLE_GUARD", guard))
            executable = root / "test"
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", temp, "-I", str(SRC), str(root / "test.cpp"),
                            str(SRC / "outbox.cpp"), str(SRC / "pending.cpp"), "-o", str(executable)],
                           check=True)
            for scenario in ("first", "invalid", "queued", "emitted", "duplicate", "multiple", "capacity",
                             "short_write", "rename", "config_failure"):
                for operation in (("put",) if scenario == "invalid" else ("put", "delete")):
                    with self.subTest(scenario=scenario, operation=operation):
                        subprocess.run([str(executable), scenario, operation], check=True)
            for scenario in ("renumber_pending", "renumber_stored", "renumber_foreign", "renumber_unhealthy",
                             "renumber_after_delete", "firmware_progress"):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(executable), scenario, "put"], check=True)
