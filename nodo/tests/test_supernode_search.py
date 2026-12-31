"""Comprueba la admisión local y la selección de ofertas de supernodo."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_tx_ack_timing import SRC, function


HARNESS = r'''
#include <algorithm>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <optional>
#include <vector>
#include "route_trace.h"

using std::min;
constexpr uint32_t kSnBackoffMinMs = 5000;
constexpr uint32_t kSnBackoffMaxMs = 60000;
uint64_t clock_ms = 0;
uint32_t millis() { return static_cast<uint32_t>(clock_ms); }
int64_t esp_timer_get_time() { return static_cast<int64_t>(clock_ms * 1000); }

struct Config {
    uint8_t node_id = 3, max_ttl = 4, max_retries = 2;
    bool super_node = false, relay_enabled = true;
    uint32_t gateway_wait_ms = 90000, sn_offer_wait_ms = 1000, ack_timeout_ms = 3000;
} g_cfg;

namespace diag {
template <typename... Args>
void log(const char*, const char*, const char*, const char*, Args...) {}
}
namespace protocol {
constexpr uint8_t kFrameSnRouteRequest = 0x26;
}
namespace fwnet {
bool firmwareOnly() { return false; }
bool transferActive() { return false; }
std::vector<uint8_t> selected;
void replyRoute(const uint8_t* path, uint8_t size) { selected.assign(path, path + size); }
}
namespace nodeclock {
bool synced() { return true; }
void sync(uint32_t) {}
}

struct LoraP2P {
    enum class Status { OK, TX_FAILED, NOT_INITIALIZED };
    struct RxFrame {
        uint8_t hop_src=0, hop_dst=0, origin_id=0, dest_id=0, ttl=0, payload_length=0;
        int16_t rssi=-80;
        uint8_t payload[32]={};
    };
    Status result=Status::OK;
    unsigned attempts=0;
    uint16_t last_sequence=0;
    static const char* statusToString(Status) { return "simulated_radio_status"; }
    Status sendRoute(uint8_t hop, uint8_t destination, uint16_t sequence, uint8_t type,
                     const uint8_t* payload, size_t size, uint8_t ttl) {
        assert(!hop && !destination && type==protocol::kFrameSnRouteRequest && ttl==g_cfg.max_ttl);
        assert(size==3 && payload[0]==1 && payload[1]==1 && payload[2]==g_cfg.node_id);
        ++attempts;
        last_sequence=sequence;
        return result;
    }
    void forwardFrame(const RxFrame&, uint8_t) { assert(false); }
    void setSampleIdentity(uint8_t) {}
    Status sendTelemetryCustody(uint16_t, uint32_t, const float*, const uint8_t*, uint8_t,
                                uint8_t, const uint8_t*, uint8_t) { return Status::OK; }
} lora;

struct Outbox {
    struct Entry {
        uint16_t seq=1;
        uint32_t capture_ms=100;
        float values[1]={16};
        uint8_t st[1]={0}, n_values=1, identity=3;
    } entry;
    size_t count() const { return 1; }
    Entry* oldest(uint8_t) { return &entry; }
} outbox;
struct PendingQueue {
    static constexpr size_t kCapacity = 32;
    size_t count() const { return 0; }
    void push(uint16_t, const float*, const uint8_t*, uint8_t, uint32_t, uint8_t,
              uint32_t, uint32_t, uint32_t, const uint8_t*, bool) {}
} pending;
struct {
    bool hasParent() { return false; }
} mesh;
uint16_t g_lora_seq=20;
uint8_t g_led_search_failures=0;
void nextSeq() { ++g_lora_seq; }
bool firmwareDownloadActive() { return false; }
void catalogSenderTick(uint32_t) {}
uint32_t fixOutboxTs(Outbox::Entry&) { return 1000; }

// SEARCH_STATE
// SEARCH_HANDLERS

void tick(uint64_t at) {
    clock_ms=at;
    snClientTick(millis());
}

void offer(uint16_t request, uint8_t quality, int16_t rssi, std::vector<uint8_t> path) {
    LoraP2P::RxFrame frame;
    frame.origin_id=path.back();
    frame.dest_id=path.front();
    frame.hop_src=path[1];
    frame.hop_dst=path.front();
    frame.rssi=rssi;
    frame.payload_length=static_cast<uint8_t>(9+path.size());
    frame.payload[0]=quality;
    frame.payload[1]=1;
    std::memcpy(frame.payload+6,&request,2);
    frame.payload[8]=static_cast<uint8_t>(path.size());
    std::memcpy(frame.payload+9,path.data(),path.size());
    handleRouteOffer(frame);
}

int main() {
    g_sn_have_offer=true;
    g_sn_target=8;
    g_sn_request_seq=14;
    g_sn_backoff_ms=20000;
    constexpr uint64_t start = uint64_t(UINT32_MAX) - 4999;
    lora.result=LoraP2P::Status::TX_FAILED;
    tick(start);
    assert(lora.attempts==1 && g_sn_state==SnState::IDLE && g_sn_backoff_ms==20000);
    assert(g_sn_have_offer && g_sn_target==8 && g_sn_request_seq==14 && g_led_search_failures==0);
    tick(start+4999);
    assert(lora.attempts==1);

    lora.result=LoraP2P::Status::NOT_INITIALIZED;
    tick(start+5000);
    assert(lora.attempts==2 && g_sn_state==SnState::IDLE && g_sn_backoff_ms==20000);
    tick(start+9999);
    assert(lora.attempts==2);

    lora.result=LoraP2P::Status::OK;
    constexpr uint64_t admitted = start+10000;
    tick(admitted);
    assert(lora.attempts==3 && g_sn_state==SnState::WAIT_OFFERS && !g_sn_have_offer);
    const auto sequence = g_sn_request_seq;
    assert(sequence==lora.last_sequence);
    offer(sequence-1,31,-50,{3,9});
    assert(!g_sn_have_offer);
    offer(sequence,31,-44,{3,5,6});
    offer(sequence,18,-91,{3,2});
    assert(g_sn_target==2 && g_sn_path_len==2);
    tick(admitted+6000);
    assert(g_sn_state==SnState::WAIT_OFFERS && fwnet::selected.empty());
    offer(sequence,20,-89,{3,4});
    tick(admitted+30999);
    assert(g_sn_state==SnState::WAIT_OFFERS);
    offer(sequence,20,-71,{3,7});
    tick(admitted+31000);
    assert(g_sn_state==SnState::DELIVER && g_sn_backoff_ms==kSnBackoffMinMs);
    assert(fwnet::selected==std::vector<uint8_t>({3,7}) && g_led_search_failures==0);
    offer(sequence,31,-40,{3,9});
    assert(g_sn_target==7);

    g_sn_state=SnState::IDLE;
    constexpr uint64_t next_round=uint64_t(UINT32_MAX)*2 - 1000;
    tick(next_round);
    assert(lora.attempts==4 && g_sn_state==SnState::WAIT_OFFERS);
    tick(next_round+30999);
    assert(g_sn_state==SnState::WAIT_OFFERS);
    tick(next_round+31000);
    assert(g_sn_state==SnState::IDLE && g_led_search_failures==1 && g_sn_backoff_ms==10000);
}
'''


class SupernodeSearchTests(unittest.TestCase):
    def test_local_rejection_uses_short_retry_and_admitted_request_compares_all_offers(self):
        source = (SRC / "main.cpp").read_text()
        state = source[source.index("enum class SnState"):source.index("void printBanner()")]
        handlers = "\n".join(function(source, signature) for signature in (
            "void handleRouteOffer(const LoraP2P::RxFrame& f)", "void snClientTick(uint32_t now)"))
        harness = HARNESS.replace("// SEARCH_STATE", state).replace("// SEARCH_HANDLERS", handlers)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_file = root / "test.cpp"
            executable = root / "test"
            source_file.write_text(harness)
            subprocess.run(["c++", "-std=c++17", "-I", str(SRC), str(source_file), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)
