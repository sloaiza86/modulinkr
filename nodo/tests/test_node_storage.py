"""Prueba la custodia, las bajas confirmadas y los contadores de arranque con LittleFS simulado."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from firmware_test_runtime import FLASH_RUNTIME
from identity_fixture import CPP as IDENTITY
from test_tx_ack_timing import SRC, function


ESP = r'''
#pragma once
enum esp_reset_reason_t {
    ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT,
    ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_BROWNOUT, ESP_RST_SDIO, ESP_RST_DEEPSLEEP
};
inline esp_reset_reason_t esp_reset_reason() { return ESP_RST_SW; }
'''

DRIVER = r'''
#include <iostream>
#include <memory>
#include "config.h"
#include "health.h"
#include "outbox.h"
#include "protocol.h"
#include <esp_system.h>
namespace fwnet { bool firmwareOnly() { return false; } }
namespace diag { template<class... T> void log(T...) {} }
namespace nodeclock {
    uint32_t epochNow() { return 1800000000; }
    bool synced() { return true; }
}
cfg::Config g_cfg;
health::Record g_health;
uint32_t g_radio_observation_start_ms=0, g_custody_rx=0;
bool g_radio_observation_start_known=false;
uint16_t g_lora_seq=0;
void nextSeq() { ++g_lora_seq; }
Outbox outbox;
PendingQueue pending;
bool g_configured=true;
namespace fwbcast { bool checkpointForRestart() { return true; } }
namespace configstore {
    bool applied=false, cleared=false;
    uint32_t pendingAt() { return cleared ? 0 : nodeclock::epochNow(); }
    bool awaitingUsbConfirmation() { return false; }
    bool usbBackupPending() { return false; }
    bool trialPending() { return false; }
    bool remotePending() { return true; }
    const char* applyRemotePending(bool&) { applied=true; return nullptr; }
    void clearPending() { cleared=true; }
    char* readPending(size_t&) { std::abort(); }
}
namespace cfgota { enum class Result { APPLIED }; }
using RemoteConfigText=std::unique_ptr<char, decltype(&free)>;
cfgota::Result prepareRemoteConfig(const char*,size_t,bool,RemoteConfigText&,size_t&,char*,size_t) { std::abort(); }
cfgota::Result applyConfig(const char*,size_t,char*,size_t) { std::abort(); }
void delay(uint32_t) {}
struct { bool restarted=false; void restart(){restarted=true;} } ESP;
struct LoraP2P {
    struct RxFrame {
        uint8_t origin_id=2,hop_src=2,payload_length=9,payload[9]={};
        uint16_t seq=7;
        deviceid::Stamp identity{};
    };
    unsigned acknowledgements=0, offers=0, space=0;
    void sendSnOffer(uint8_t,uint16_t,uint8_t,uint8_t available,uint32_t) {
        ++offers;
        space=available;
    }
    void sendRoute(uint8_t,uint8_t,uint16_t,uint8_t,const uint8_t* body,uint8_t,uint8_t) {
        ++offers;
        space=body[1];
    }
    void sendAck(uint8_t,uint16_t,uint16_t,uint8_t status,uint8_t=0,uint32_t=0,uint32_t=0) {
        if(status==protocol::kAckOkViaNbiot) ++acknowledgements;
    }
} lora;
bool g_offer_pending=false;
uint8_t g_offer_path[16]={2,1},g_offer_path_len=0,g_offer_dest=2;
uint16_t g_offer_request_seq=1;
uint32_t g_offer_due_ms=0;
long random(long first,long) { return first; }
struct { bool ready(){return true;} uint8_t csqRaw(){return 10;} } nbsvc;

// HANDLERS

void fault(const std::string& kind) {
    fs_read_fail=kind=="read";
    fs_fail=kind=="open";
    fs_short_write=kind=="short";
    fs_rename_fail=kind=="rename";
}

int main(int argc,char** argv) {
    assert(argc==3);
    const std::string operation=argv[1], mode=argv[2];
    if(operation=="health") {
        assert(health::load(g_health));
        g_health.boots=27;
        g_health.maintenance_id=311;
        assert(health::save(g_health));
        g_health={};
        fault(mode);
        bootHealth();
        fault("none");
        if(mode=="read")assert(!health::save(g_health));
        health::Record stored;
        assert(health::load(stored));
        std::cout << stored.boots << ' ' << stored.maintenance_id;
        return 0;
    }

    outbox.begin(100);
    LoraP2P::RxFrame f;
    assert(deviceid::peer(2,f.identity));
    const uint32_t ts=nodeclock::epochNow();
    memcpy(f.payload,&ts,4);
    if(operation=="offer") {
        g_cfg.node_id=deviceid::address();
        g_cfg.super_node=true;
        g_cfg.nb_relay_enabled=mode!="disabled";
        g_cfg.relay_queue_max=2;
        const float own_value=15;
        assert(outbox.push(g_cfg.node_id,1,&own_value,nullptr,1,100,ts,true));
        acceptCustody(f);
        f.payload_length=2;
        handleSnRequest(f);
        assert(g_offer_pending==g_cfg.nb_relay_enabled);
        if(mode=="routed")g_offer_path_len=2;
        if(mode=="filled"){
            ++f.seq;
            f.payload_length=9;
            acceptCustody(f);
        }
        if(mode=="revoked")g_cfg.nb_relay_enabled=false;
        offerTick(millis());
        std::cout << lora.offers << ' ' << lora.space;
        return 0;
    }
    if(operation=="custody") {
        g_cfg.super_node=true;
        g_cfg.nb_relay_enabled=mode!="disabled";
        g_cfg.relay_enabled=mode=="disabled";
        g_cfg.node_id=deviceid::address();
        g_cfg.relay_queue_max=mode=="enabled"?128:1;
        if(mode=="reduced"){
            g_cfg.relay_queue_max=2;
            acceptCustody(f);
            ++f.seq;
            acceptCustody(f);
            outbox=Outbox{};
            outbox.begin(200);
            g_cfg.relay_queue_max=1;
            acceptCustody(f);
            ++f.seq;
            acceptCustody(f);
            assert(outbox.count()==2 && g_custody_rx==2 && lora.acknowledgements==3);
            for(uint16_t seq : {7,8}){
                assert(outbox.remove(f.origin_id,seq,f.identity.boot,ts,f.identity.uid));
                acceptCustody(f);
                assert(outbox.count()==1 && outbox.oldest()->seq==seq+1);
            }
            std::cout << outbox.count() << ' ' << g_custody_rx << ' ' << lora.acknowledgements;
            return 0;
        }
        acceptCustody(f);
        if(mode=="reboot"){
            outbox=Outbox{};
            outbox.begin(200);
        }
        if(mode=="conflict")f.payload[8]=1;
        acceptCustody(f);
        ++f.seq;
        acceptCustody(f);
        std::cout << outbox.count() << ' ' << g_custody_rx << ' ' << lora.acknowledgements;
        return 0;
    }

    const float value=12.5;
    const uint8_t status=0;
    if(operation=="restart") {
        g_cfg.node_id=deviceid::address();
        const auto owner=deviceid::own();
        if(mode!="empty") {
            assert(pending.push(7,&value,&status,1,100,255,90,ts,0,&owner));
            if(mode=="emitted")
                assert(pending.txResult(7,255,owner.boot,ts,owner.uid,f.identity.uid,101,true));
        }
        fault(mode);
        pendingTick();
        fault("none");
        Outbox recovered;
        recovered.begin(0);
        const auto* sample=recovered.oldest();
        if(sample) {
            assert(sample->origin==g_cfg.node_id && sample->seq==7 && sample->ts==ts);
            assert(sample->identity.boot==owner.boot && !memcmp(sample->identity.uid,owner.uid,6));
            assert(sample->n_values==1 && sample->values[0]==value);
        }
        std::cout << configstore::applied << ' ' << configstore::cleared << ' ' << ESP.restarted
                  << ' ' << recovered.count() << ' ' << pending.count();
        return 0;
    }
    assert(outbox.push(2,7,&value,&status,1,100,ts,true,nullptr,0,0,&f.identity));
    const auto previous=files.at("/outbox.bin");
    outbox.oldest()->receipt_bit=1;
    fault(mode);
    const size_t released=operation=="ack" ? outbox.remove(2,7,f.identity.boot,ts,f.identity.uid)
                                           : outbox.finishBatch(1);
    fault("none");
    Outbox recovered;
    recovered.begin(100);
    if(mode!="none") {
        assert(previous==files.at("/outbox.bin"));
        const auto* retry=recovered.oldest();
        assert(retry && retry->seq==7 && retry->ts==ts && retry->identity.boot==f.identity.boot);
        assert(!memcmp(retry->identity.uid,f.identity.uid,6) && retry->values[0]==value);
    }
    std::cout << released << ' ' << outbox.count() << ' ' << recovered.count();
}
'''


class NodeStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / 'Arduino.h').write_text(FLASH_RUNTIME)
        (root / 'LittleFS.h').write_text('#include "Arduino.h"\n')
        (root / 'esp_system.h').write_text(ESP)
        source = (SRC / 'main.cpp').read_text()
        custody = function(source, 'void acceptCustody(const LoraP2P::RxFrame& f, const uint8_t* path=nullptr, uint8_t path_len=0)')
        start = source.index('    if (fs_ready) {', source.index('// Registro de salud.', source.index('void setup() {')))
        end = source.index('\n    }', start) + len('\n    }')
        boot = 'void bootHealth(){ const bool fs_ready=true;\n' + source[start:end] + '\n}'
        checkpoint = function(source, 'const char* prepareConfigSamples(uint8_t proposed_origin)')
        pending = function(source, 'void pendingTick()')
        request = function(source, 'void handleSnRequest(const LoraP2P::RxFrame& f)')
        offer = function(source, 'void offerTick(uint32_t now)')
        handlers = '\n'.join((custody, boot, checkpoint, pending, request, offer))
        (root / 'driver.cpp').write_text(IDENTITY + DRIVER.replace('// HANDLERS', handlers))
        cls.binary = root / 'storage'
        library = SRC.parent / '.pio/libdeps/atom-lite/ArduinoJson/src'
        subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-Wno-deprecated-declarations',
                        '-I',str(root),'-I',str(SRC),'-I',str(library),str(root / 'driver.cpp'),
                        str(SRC / 'outbox.cpp'), str(SRC / 'pending.cpp'), str(SRC / 'health.cpp'),
                        '-o',str(cls.binary)], check=True)

    def observe(self, operation, mode):
        return subprocess.check_output([self.binary, operation, mode], text=True)

    def test_confirmed_removal_survives_restart(self):
        for operation in ('ack', 'batch'):
            with self.subTest(operation=operation):
                self.assertEqual(self.observe(operation, 'none'), '1 0 0')

    def test_scheduled_config_never_restarts_with_volatile_samples(self):
        self.assertEqual(self.observe('restart', 'empty'), '1 1 1 0 0')
        for mode in ('queued', 'emitted', 'short', 'rename'):
            with self.subTest(mode=mode):
                result = self.observe('restart', mode)
                if mode in ('short', 'rename'):
                    self.assertEqual(result, '0 0 0 0 1')
                else:
                    self.assertEqual(result, '1 1 1 1 1')

    def test_interrupted_removal_keeps_last_durable_sample(self):
        for operation in ('ack', 'batch'):
            for fault in ('open', 'short', 'read', 'rename'):
                with self.subTest(operation=operation, fault=fault):
                    self.assertEqual(self.observe(operation, fault), '0 1 1')

    def test_health_boot_preserves_counters_after_failed_read_or_write(self):
        self.assertEqual(self.observe('health', 'none'), '28 311')
        for fault in ('open', 'short', 'read', 'rename'):
            with self.subTest(fault=fault):
                self.assertEqual(self.observe('health', fault), '27 311')

    def test_custody_acknowledges_duplicate_once_per_request_without_consuming_another_slot(self):
        self.assertEqual(self.observe('custody', 'enabled'), '2 2 3')

    def test_cellular_custody_permission_is_independent_of_mesh_relay(self):
        self.assertEqual(self.observe('custody', 'disabled'), '0 0 0')

    def test_full_custody_quota_still_acknowledges_identical_retransmission(self):
        self.assertEqual(self.observe('custody', 'limited'), '1 1 2')
        self.assertEqual(self.observe('custody', 'reboot'), '1 1 2')
        self.assertEqual(self.observe('custody', 'conflict'), '1 1 1')

    def test_reduced_quota_preserves_previous_custody_until_delivered(self):
        self.assertEqual(self.observe('custody', 'reduced'), '1 3 4')

    def test_mobile_offers_recheck_quota_and_permission_after_waiting(self):
        for mode in ('direct', 'routed', 'filled', 'revoked', 'disabled'):
            with self.subTest(mode=mode):
                expected = '1 1' if mode in ('direct', 'routed') else '0 0'
                self.assertEqual(self.observe('offer', mode), expected)
