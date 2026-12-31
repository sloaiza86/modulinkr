"""Comprueba el reloj con las rutas reales de recepción, captura y reserva de sesión."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_mesh_beacon import HARNESS
from test_write_commands import ARDUINO, SRC


CLOCK = r'''
struct { uint8_t node_id=3; bool relay_enabled=true; } g_cfg;
bool g_reg_tx_pending=true, g_registered=false, g_reg_recovery=false, g_lora_ready=true;
int g_health_tx_left=0,g_health_tx_ms=0,g_reg_backoff_ms=0,g_reg_next_ms=0,g_reg_frag_next=0;
int g_relay_down=0,kHealthRepeats=3,kRegBackoffMinMs=1,kRegBackoffMaxMs=9,g_lora_seq=0;
void nextSeq(){++g_lora_seq;}
void recordRadioLinkRecovery(){}
namespace deviceid{
int renewals=0;bool allow=true;
bool renewSession(){
    ++renewals;
    if (allow) currentStamp().boot=17+renewals;
    return allow;
}
}
void handleWelcome(const LoraP2P::RxFrame&);
bool capture();

int main(int argc, char** argv){
    const std::string scenario=argv[1];
    constexpr uint32_t epoch=1700000000;
    mesh.begin(3,90000,-100,6,3,true);
    auto beacon=[&](uint32_t now,uint32_t stamp,uint16_t seq,uint8_t hop_src=2,
                    uint8_t parent=255,uint32_t boot=42,uint8_t origin=255) {
        clock_us=uint64_t(now)*1000000;
        LoraP2P::RxFrame f;f.hop_src=hop_src;f.origin_id=origin;f.seq=seq;f.payload[1]=parent;
        f.identity.boot=boot;memcpy(f.payload+3,&stamp,4);handleBeacon(f);
    };
    auto welcome=[&](uint32_t now,uint32_t stamp,uint16_t seq,uint8_t hop_src=2,uint8_t origin=255) {
        clock_us=uint64_t(now)*1000000;
        LoraP2P::RxFrame f;f.payload_length=5;f.hop_dst=3;f.dest_id=3;f.origin_id=origin;f.hop_src=hop_src;f.seq=seq;
        memcpy(f.payload,&stamp,4);f.payload[4]=protocol::kAckOk;handleWelcome(f);
    };
    if(scenario=="resume"){
        constexpr uint32_t rollover=4294967;
        beacon(rollover-3,epoch,65535);
        beacon(rollover+7,epoch+8,0);
        assert(nodeclock::epochNow()==epoch+10);
        clock_us+=8000000;
        assert(nodeclock::epochNow()==epoch+16);
        assert(nodeclock::epochAt(uint32_t(uint64_t(rollover+2)*1000))==epoch+5);
        return 0;
    }
    if(scenario=="long_gap"){
        beacon(1,epoch,1000);
        beacon(10001,epoch+10100,50000);
        assert(nodeclock::epochNow()==epoch+10000);
        beacon(10030,epoch+10100,50000);
        assert(nodeclock::epochNow()==epoch+10029);
        beacon(10031,epoch+10130,50001);
        assert(nodeclock::epochNow()==epoch+10130);
        beacon(10032,epoch+50,49999);
        assert(nodeclock::epochNow()==epoch+10131);
        return 0;
    }
    if(scenario=="initial_fallback"){
        nodeclock::syncIfUnset(0);
        assert(!nodeclock::synced());
        nodeclock::syncIfUnset(epoch);
        assert(nodeclock::epochNow()==epoch);
        nodeclock::syncIfUnset(epoch+30);
        assert(nodeclock::epochNow()==epoch);
        beacon(1,epoch+1,23);
        nodeclock::syncIfUnset(epoch-30);
        assert(nodeclock::epochNow()==epoch+1);
        nodeclock::sync(epoch+30);
        assert(nodeclock::epochNow()==epoch+30);
        return 0;
    }
    if(scenario=="bootstrap"){
        welcome(1,epoch,43);
        assert(g_registered && !nodeclock::synced());
        beacon(2,0,44);
        assert(mesh.hasParent() && !nodeclock::synced());
        welcome(3,epoch,45);
        assert(nodeclock::epochNow()==epoch);
        return 0;
    }
    beacon(1,epoch,23);
    assert(nodeclock::epochNow()==epoch && capture());
    if(scenario=="child"){
        beacon(12,epoch-20,24,4,3);
        beacon(13,epoch-35,25,2,255,42,7);
        welcome(14,epoch-50,26,4);
        welcome(15,epoch-55,27,2,7);
        assert(g_registered && nodeclock::epochNow()==epoch+14);
        beacon(16,epoch+16,24);
        assert(nodeclock::epochNow()==epoch+16);
    }else if(scenario=="reorder"){
        beacon(11,epoch,23);
        welcome(12,epoch-50,22);
        welcome(13,epoch+17,25);
        assert(nodeclock::epochNow()==epoch+17);
        beacon(14,epoch,24);
        assert(nodeclock::epochNow()==epoch+18);
        beacon(15,epoch+30,26,2,255,43);
        beacon(16,epoch-2000,65500);
        assert(nodeclock::epochNow()==epoch+31);
    }else if(scenario=="delay"){
        beacon(121,epoch+108,27);
        assert(nodeclock::epochNow()==epoch+120);
        uint32_t last=nodeclock::epochNow();
        for(size_t elapsed=1;elapsed<=48;++elapsed){
            clock_us+=1000000;
            assert(nodeclock::epochNow()>=last);
            last=nodeclock::epochNow();
            assert(capture());
        }
        assert(last==epoch+156);
        welcome(180,epoch+169,29);
        beacon(181,epoch+153,28);
        assert(nodeclock::epochNow()==epoch+170);
    }else if(scenario=="real_backwards"){
        beacon(121,epoch+120,27);assert(capture());
        beacon(130,epoch-3600,28);
        assert(nodeclock::epochNow()==epoch-3600);
        deviceid::allow=false;
        assert(!capture() && deviceid::renewals==1 && lora.alarms==0);
        deviceid::allow=true;
        assert(capture() && deviceid::renewals==2 && lora.alarms==1);
        assert(capture() && lora.alarms==1);
        return 0;
    }else return 2;
    assert(capture() && deviceid::renewals==0 && lora.alarms==0);
}
'''


class GatewayClockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        root=Path(directory.name)
        source=(SRC/'main.cpp').read_text()
        start=source.index('    const uint32_t capture_ms = millis();\n    const uint32_t ts')
        end=source.index('    last_capture=ts;',start)+len('    last_capture=ts;')
        handlers=source[source.index('void handleBeacon('):source.index('void updateRegisterParent(')]
        prelude=HARNESS.split('int main()')[0].replace(
            'unsigned long rxResync()', '''enum class Status{OK};
    Status forwardFrame(const RxFrame&,uint8_t){return Status::OK;}
    struct { void clear(){} } registerParentProgress;
    void clearDirectRegisterBackoff(){}
    int alarms=0;
    template<typename... T> void sendRoute(T...){++alarms;}
    unsigned long rxResync()''')
        (root/'test.cpp').write_text(prelude+CLOCK+handlers+'\nbool capture(){\n'+source[start:end]+'\nreturn true;\n}')
        (root/'Arduino.h').write_text(ARDUINO+'\ninline long random(long low,long){return low;}\n')
        (root/'esp_timer.h').write_text(
            '#pragma once\nextern uint64_t clock_us;\ninline int64_t esp_timer_get_time(){return clock_us;}\n'
            'using portMUX_TYPE=int;\n#define portMUX_INITIALIZER_UNLOCKED 0\n'
            'inline void portENTER_CRITICAL(int*){} inline void portEXIT_CRITICAL(int*){}\n')
        cls.exe=root/'test'
        subprocess.run(['c++','-std=c++17','-I',str(root),'-I',str(SRC),str(root/'test.cpp'),
                        str(SRC/'mesh.cpp'),str(SRC/'nodeclock.cpp'),'-o',str(cls.exe)],check=True)

    def test_gateway_references(self):
        for scenario in ('initial_fallback','bootstrap','child','reorder','delay','real_backwards','resume','long_gap'):
            with self.subTest(scenario=scenario):
                subprocess.run([str(self.exe),scenario],check=True)
