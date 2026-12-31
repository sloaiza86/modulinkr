"""Comprueba el uso de un eco como turno de registro y la continuidad sin ecos."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from identity_fixture import CPP as IDENTITY_CPP
from test_tx_ack_timing import function
from test_write_commands import ARDUINO, SRC


PRELUDE = r'''
#include <cassert>
#include <algorithm>
#include "mesh.h"
#include "relay_register_window.h"
#include "register_parent_progress.h"
using std::min;
uint64_t clock_us=10000000;
Mesh mesh;
struct {bool relay_enabled=true;uint32_t beacon_timeout_ms=90000;} g_cfg;
bool g_trial_active=false,g_fw_trial_active=false;
uint32_t g_trial_start_ms=0,g_registration_trial_ms=240000,g_fw_trial_start=0,g_firmware_trial_ms=240000;
constexpr uint32_t kRegBackoffMaxMs=60000;
bool g_reg_recovery=false,g_reg_owes_echo=false,g_registered=false,g_reg_tx_pending=false,g_lora_ready=true;
uint8_t g_reg_parent=0,g_reg_frag_next=0,g_reg_frag_total=4,g_reg_catalog[256]={};
size_t g_reg_catalog_len=128;
constexpr size_t kRegFragMax=32;
uint32_t g_reg_next_ms=0,g_reg_backoff_ms=0;
constexpr uint32_t kRegBackoffMinMs=5000;
namespace diag {template<typename... T> void log(T...) {}}
struct LoraP2P{
    enum class Status{OK,TX_FAILED,REGISTER_BACKOFF};
    RelayRegisterWindow relayRegisterWindow;
    RegisterParentProgress registerParentProgress;
    bool securityEnabled(){return true;}
    bool cancelBusyRegister(uint8_t,uint8_t){return false;}
    void clearDirectRegisterBackoff(){}
    bool directRegisterContention() const{return false;}
    bool free=true,reject=false;uint32_t air=8692;uint8_t count=0,part=0;
    bool canSendImmediately(){return free;}
    uint32_t frameAirtimeMs(size_t){return air;}
    Status sendNodeRegister(uint8_t,uint8_t idx,uint8_t,const uint8_t*,uint8_t){
        if(reject)return Status::TX_FAILED;
        ++count;part=idx;return Status::OK;
    }
    static const char* statusToString(Status){return "";}
} lora;
'''

CASES = r'''
int main(int argc,char** argv){
    const std::string mode=argv[1];
    const deviceid::Stamp root{{1,2,3,4,5,6}, 8, {}};
    mesh.begin(2,90000,-100,6,3,true);
    mesh.onBeacon(1,1,255,-50,10,5,1700000000,1700000000,millis(),root);
    updateRegisterParent(millis());
    RegisterInvitation grant{1,10,8,millis()};
    uint16_t seq;uint8_t ttl;uint32_t epoch,stamp;
    if(mode=="seven_empty" || mode=="seven_known" || mode=="seven_leaf" || mode=="seven_advertised"){
        g_reg_catalog_len=7*kRegFragMax;g_reg_frag_total=7;
        if(mode=="seven_known")mesh.learnRoute(6,7,millis());
        if(mode=="seven_advertised")mesh.onBeacon(7,3,2,-65,10,3,0,0,millis(),root);
        g_cfg.relay_enabled=mode!="seven_leaf";
        const size_t slots=mode=="seven_empty"?10:mode=="seven_leaf"?7:13;
        unsigned echoes=0,last_echo=0;
        for(unsigned tick=0;tick<slots;++tick){
            clock_us=(10000UL+tick*30000UL)*1000;
            if(mode=="seven_advertised")mesh.onBeacon(7,3,2,-65,40+tick,3,0,0,millis(),root);
            grant.seq=10+tick;grant.received_ms=millis();
            mesh.onBeacon(1,1,255,-50,grant.seq,5,0,0,millis(),root);
            const auto count=lora.count;
            useRegisterInvitation(grant);
            if(lora.count>count){
                assert(g_reg_tx_pending && lora.part==count);
                g_reg_tx_pending=false;++g_reg_frag_next;
                g_reg_next_ms=millis()+20000;
            }else{
                ++echoes;
                assert(lora.relayRegisterWindow.downstreamTurn(grant.seq));
                if(last_echo && mode!="seven_empty")assert(tick-last_echo<=2);
                last_echo=tick;
            }
            mesh.echoDue(millis()+500,seq,ttl,epoch,stamp);
            registrationTick(millis()+22000);assert(lora.count==g_reg_frag_next);
        }
        assert(lora.count==7 && echoes==slots-7);
        return 0;
    }
    if(mode=="first" || mode=="recovery" || mode=="leaf"){
        g_reg_recovery=mode!="first";g_cfg.relay_enabled=mode!="leaf";
        if(mode=="recovery")mesh.learnRoute(6,7,millis());
        useRegisterInvitation(grant);
        assert(lora.count==1 && lora.part==0 && g_reg_tx_pending);
        assert(!mesh.echoDue(millis()+500,seq,ttl,epoch,stamp));
        g_reg_tx_pending=false;g_reg_frag_next=1;
        useRegisterInvitation(grant);assert(lora.count==1);
        grant.seq++;mesh.onBeacon(1,1,255,-50,11,5,0,0,millis(),root);
        useRegisterInvitation(grant);
        if(mode=="recovery"){
            assert(lora.count==1 && lora.relayRegisterWindow.downstreamTurn(11));
            assert(mesh.echoDue(millis()+500,seq,ttl,epoch,stamp) && seq==11);
            registrationTick(millis()+20000);assert(lora.count==1);
            clock_us+=30000000;
            ++grant.seq;grant.received_ms=millis();
            mesh.onBeacon(1,1,255,-50,grant.seq,5,0,0,millis(),root);
            useRegisterInvitation(grant);assert(lora.count==2);
        }else{
            assert(lora.count==2);g_reg_tx_pending=false;g_reg_frag_next=2;
            ++grant.seq;grant.received_ms=millis();mesh.onBeacon(1,1,255,-50,grant.seq,5,0,0,millis(),root);
            useRegisterInvitation(grant);
            if(mode=="leaf")assert(lora.count==3);
            else{
                assert(lora.count==2 && lora.relayRegisterWindow.downstreamTurn(grant.seq));
                assert(mesh.echoDue(millis()+500,seq,ttl,epoch,stamp));
                ++grant.seq;grant.received_ms=millis();mesh.onBeacon(1,1,255,-50,grant.seq,5,0,0,millis(),root);
                useRegisterInvitation(grant);assert(lora.count==3);
            }
        }
        return 0;
    }
    if(mode=="no_echo")grant.parent=0;
    if(mode=="wrong_parent")grant.parent=4;
    if(mode=="late")grant.received_ms-=1000;
    if(mode=="fast")lora.air=100;
    if(mode=="protected")lora.free=false;
    if(mode=="welcome_due"){g_reg_next_ms=millis()+6500;g_reg_recovery=true;}
    if(mode=="already_registered")g_registered=true;
    if(mode=="rejected")lora.reject=true;
    if(mode=="pending")g_reg_tx_pending=true;
    useRegisterInvitation(grant);
    assert(lora.count==0 && mesh.echoDue(millis()+500,seq,ttl,epoch,stamp));
    if(mode=="already_registered"||mode=="pending")return 0;
    lora.free=true;lora.reject=false;
    if(mode=="welcome_due"){
        registrationTick(g_reg_next_ms-1);
        assert(lora.count==0);
    }
    const bool tracked=mode=="protected" || mode=="welcome_due" || mode=="rejected";
    registrationTick(millis()+7000);
    if(tracked){
        assert(lora.count==0);
        registrationTick(millis()+62000);
    }
    assert(lora.count==1 && lora.part==0);
}
'''


class RegisterBeaconTurnTests(unittest.TestCase):
    def test_turn_and_fallback(self):
        source=(SRC/'main.cpp').read_text()
        logic=(function(source,'void updateRegisterParent(uint32_t now, uint8_t heard_parent = 0, uint16_t seq = 0)')+function(source,'void registrationTick(uint32_t now)')
               +source[source.index('struct RegisterInvitation {'):source.index('// SN_REQUEST entrante')])
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'Arduino.h').write_text(ARDUINO+'\ninline long random(long low,long){return low;}\n')
            (root/'test.cpp').write_text(IDENTITY_CPP+PRELUDE+logic+CASES)
            binary=root/'test'
            subprocess.run(['c++','-std=c++17','-I',str(root),'-I',str(SRC),str(root/'test.cpp'),
                            str(SRC/'mesh.cpp'),'-o',str(binary)],check=True)
            for scenario in ('seven_empty','seven_known','seven_leaf','seven_advertised','first','recovery','leaf','no_echo','wrong_parent','late','fast','protected','welcome_due','already_registered','rejected','pending'):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary),scenario],check=True)
