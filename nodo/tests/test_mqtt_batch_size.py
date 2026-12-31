from identity_fixture import CPP as IDENTITY_CPP
"""Ejecuta batchTick con ArduinoJson y la bandeja reales, sin radio ni módem."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from test_mqtt_status import ARDUINO, SRC
from test_route_trace import FS

HARNESS=r'''
#include <Arduino.h>
#include <ArduinoJson.h>
#include <cassert>
#include <cmath>
#include <set>
#include <algorithm>
using std::min;
#include <vector>
#include "outbox.h"
#include "nbiot.h"
using std::isnan;
uint32_t now_ms=0;
std::string last_command;
namespace diag { template<class... T> void log(T...) {} }
namespace nodeclock { uint32_t epochNow() { return 1790095362; } }
struct Config { bool super_node=true,nbiot_debug=true; uint8_t node_id=200; } g_cfg;
Outbox outbox;
uint32_t fixOutboxTs(Outbox::Entry& e) { return e.ts; }
const char* firmwareIdentity() { return "0.0.64+12345678901234567890123456"; }
// BATCH_LIMITS
uint16_t g_expected_receipt_mask=0;
uint32_t g_batch_id=0,g_receipt_wait_start_ms=0,g_batches=0;
struct Service {
    unsigned catalogs=0;
    bool publishMessage(const char*,const char*){++catalogs;return true;}
    uint32_t received_id=0;
    uint16_t stored=0;
    bool accept=false, finished=true;
    std::vector<std::string> messages;
    bool ready() { return true; }
    uint16_t storedBatchMask(uint32_t id) { return received_id==id ? stored : 0; }
    bool batchPublishFinished(uint32_t) { return finished; }
    bool publish(const char* text,uint32_t,uint16_t expected_mask) {
        if (!accept) return false;
        assert(strlen(text)<=Nbiot::kMaxPublishPayloadBytes);
        JsonDocument batch;
        assert(!deserializeJson(batch, text));
        assert(expected_mask == (1u << batch["samples"].size()) - 1u);
        messages.emplace_back(text); return true;
    }
} nbsvc;
size_t g_reg_catalog_len=0; uint8_t g_reg_catalog[2048]={};
// BATCH
void checkReceiptLoss() {
    const float values[]={12.5f};
    const uint8_t status[]={0};
    deviceid::currentAddress()=g_cfg.node_id;
    for(uint16_t seq=1;seq<=3;++seq)
        assert(outbox.push(g_cfg.node_id,seq,values,status,1,10,1000+seq,true));
    nbsvc.accept=true;
    nbsvc.finished=false;
    batchTick(10000);
    assert(g_expected_receipt_mask==7 && outbox.count()==3);
    const uint32_t first=g_batch_id;
    uint32_t now=10000+kBatchAckTimeoutMs+1000;
    batchTick(now);
    assert(g_batch_id==first && nbsvc.messages.size()==1 && outbox.count()==3);
    nbsvc.finished=true;
    batchTick(++now);
    assert(outbox.count()==3 && nbsvc.messages.size()==1);
    now+=kBatchAckTimeoutMs;
    batchTick(now);
    assert(outbox.count()==3 && nbsvc.messages.size()==2 && g_batch_id!=first);
    nbsvc.received_id=first;
    nbsvc.stored=7;
    batchTick(++now);
    assert(outbox.count()==3 && nbsvc.messages.size()==2);
    nbsvc.received_id=g_batch_id;
    nbsvc.stored=8;
    batchTick(++now);
    assert(outbox.count()==3 && nbsvc.messages.size()==2);
    nbsvc.stored=5;
    nbsvc.finished=false;
    batchTick(++now);
    assert(outbox.count()==1 && outbox.oldest()->seq==2 && nbsvc.messages.size()==3);
    Outbox rebooted;
    rebooted.begin(100);
    assert(rebooted.count()==1 && rebooted.oldest()->seq==2 && rebooted.oldest()->receipt_bit==0);
    JsonDocument doc;
    assert(!deserializeJson(doc,nbsvc.messages.back()));
    assert(doc["samples"].size()==1 && doc["samples"][0]["seq"]==2);
    assert(doc["samples"][0]["ts"]==1002 && doc["samples"][0]["v"][0]==12.5);
    nbsvc.received_id=g_batch_id;
    nbsvc.stored=1;
    batchTick(++now);
    assert(!outbox.count() && !g_expected_receipt_mask);
}

int main(int argc,char** argv) {
    const int mode=argc>1 ? atoi(argv[1]) : 0;
    if (mode==5) {
        const uint32_t start=std::stoul(argv[2]);
        const float value=42;
        const uint8_t status=0;
        deviceid::currentAddress()=g_cfg.node_id;
        assert(outbox.push(g_cfg.node_id,1,&value,&status,1,start-30000,1790095362,true));
        nbsvc.accept=true;
        g_reg_catalog_len=80;
        for(uint32_t n=0;n<10;++n) batchTick(start+n*1000u);
        printf("%u %zu\n",nbsvc.catalogs,nbsvc.messages.size());
        nbsvc.received_id=g_batch_id;
        nbsvc.stored=g_expected_receipt_mask;
        batchTick(start+10000);
        batchTick(start+599999);
        printf("%u %zu\n",nbsvc.catalogs,outbox.count());
        batchTick(start+600000);
        printf("%u\n",nbsvc.catalogs);
        return 0;
    }
    if (mode==4) { checkReceiptLoss(); return 0; }
    g_cfg.nbiot_debug=mode%2;
    const bool relay=mode>=2;
    float values[8]={-3.402823e38f,3.402823e38f,1.0000001192092896f,-2,0,NAN,0.123456784f,123.456779f};
    uint8_t st[8]={0,0,0,0,0,1,0,0},path[16];
    for (uint8_t i=0;i<15;++i) path[i]=i+1;
    path[15]=200;
    deviceid::currentAddress()=relay?1:200;
    for (uint16_t seq=1;seq<=32;++seq)
        outbox.push(relay?1:200,seq,values,st,8,seq,1790095000+seq,true,
                    relay?path:nullptr,relay?16:0,1790095360);
    batchTick(10000);
    assert(outbox.count()==32 && !g_expected_receipt_mask && nbsvc.messages.empty());
    nbsvc.accept=true; batchTick(10001);
    assert(outbox.count()==32 && g_expected_receipt_mask);
    unsigned included=0;
    for (size_t i=0;i<32;++i) if (outbox.at(i)->receipt_bit) ++included;
    assert(included>0 && included<32);
    batchTick(10002); assert(nbsvc.messages.size()==1);
    uint32_t now=10003;
    while (outbox.count()) {
        nbsvc.received_id=g_batch_id; nbsvc.stored=g_expected_receipt_mask; batchTick(now++);
        assert(now<10040);
    }
    std::set<unsigned> seqs;
    for (auto& message:nbsvc.messages) {
        JsonDocument doc; assert(!deserializeJson(doc,message));
        assert(doc["schema_version"]=="4.0");
        if (g_cfg.nbiot_debug) assert(doc["debug"]["trigger"]==(relay?"relay":"failover"));
        for (JsonObject sample:doc["samples"].as<JsonArray>()) {
            unsigned seq=sample["seq"]; assert(seqs.insert(seq).second);
            assert(sample["ts"].as<uint32_t>()==1790095000+seq);
            assert(sample["path"].as<JsonArray>().size()==(relay?16:1));
            assert(sample["v"].as<JsonArray>().size()==8);
            for (size_t k=0;k<8;++k) {
                if (isnan(values[k])) assert(sample["v"][k].isNull());
                else assert(float(sample["v"][k].as<double>())==values[k]);
            }
        }
    }
    assert(seqs.size()==32 && nbsvc.messages.size()>1);
}
'''

class BatchSizeTests(unittest.TestCase):
    def test_splits_without_losing_samples_or_route_metadata(self):
        json_include=SRC.parent/'.pio/libdeps/atom-lite/ArduinoJson/src'
        self.assertTrue((json_include/'ArduinoJson.h').exists(),'Se requiere ArduinoJson del proyecto')
        source=(SRC/'main.cpp').read_text()
        body=source[source.index('void batchTick('):source.index('// Mapea parity/stopbits')]
        limits=source[source.index('constexpr uint32_t kBatchCoalesceMs'):source.index('// HEARTBEAT periódico')]
        with tempfile.TemporaryDirectory() as td:
            d=Path(td); (d/'Arduino.h').write_text(ARDUINO); (d/'LittleFS.h').write_text(FS)
            harness=HARNESS.replace('// BATCH_LIMITS',limits).replace('// BATCH',body)
            (d/'test.cpp').write_text(IDENTITY_CPP+harness)
            subprocess.run([shutil.which('clang++'),'-std=c++17','-Wall','-Wextra','-I'+td,
                '-I'+str(SRC),'-I'+str(json_include),str(d/'test.cpp'),str(SRC/'outbox.cpp'),
                '-o',str(d/'test')],check=True)
            for mode in range(5):
                with self.subTest(mode=mode): subprocess.run([str(d/'test'),str(mode)],check=True)
            for start in (100000, 30*86400000, 2**32-300000):
                with self.subTest(catalog_start=start):
                    output=subprocess.check_output([str(d/'test'), '5', str(start)], text=True)
                    self.assertEqual(output.splitlines(), ['1 1', '1 0', '2'])
