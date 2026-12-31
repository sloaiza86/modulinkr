"""Ejecuta la política de recuperación con fallos del módem y reinicios del Atom."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SRC = Path(__file__).resolve().parents[1] / "src"

ARDUINO = r'''
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
inline uint32_t clock_ms = 200000;
inline uint32_t millis() { return clock_ms; }
inline void delay(uint32_t ms) { clock_ms += ms; }
'''

NVS = r'''
#pragma once
#include <cassert>
#include <cstdint>
#include <cstring>
#include <map>
#include <string>
#include <vector>
using esp_err_t = int;
using nvs_handle_t = unsigned;
constexpr int ESP_OK=0, ESP_ERR_NVS_NOT_FOUND=1, ESP_FAIL=2, ESP_ERR_NVS_INVALID_LENGTH=3;
constexpr int NVS_READONLY=0, NVS_READWRITE=1;
using Blob = std::vector<uint8_t>;
using Key = std::pair<std::string, std::string>;
struct Handle { std::string space; bool writable; std::map<Key,Blob> pending; };
inline std::map<Key,Blob> nv;
inline std::map<nvs_handle_t,Handle> handles;
inline nvs_handle_t next_handle=0;
inline unsigned writes=0;
inline bool commit_ok=true;
inline esp_err_t nvs_open(const char* space,int mode,nvs_handle_t* handle) {
    *handle=++next_handle;
    handles.emplace(*handle,Handle{space,mode==NVS_READWRITE,{}});
    return ESP_OK;
}
inline esp_err_t nvs_get_blob(nvs_handle_t h,const char* name,void* out,size_t* len) {
    auto it=nv.find({handles.at(h).space,name});
    if (it==nv.end()) return ESP_ERR_NVS_NOT_FOUND;
    const auto& bytes=it->second;
    if (out && *len<bytes.size()) return ESP_ERR_NVS_INVALID_LENGTH;
    if (out) std::memcpy(out,bytes.data(),bytes.size());
    *len=bytes.size();
    return ESP_OK;
}
inline esp_err_t nvs_set_blob(nvs_handle_t h,const char* name,const void* data,size_t n) {
    auto& handle=handles.at(h);
    assert(handle.writable);
    const auto* bytes=static_cast<const uint8_t*>(data);
    handle.pending[{handle.space,name}]=Blob(bytes,bytes+n);
    return ESP_OK;
}
inline esp_err_t nvs_commit(nvs_handle_t h) {
    if (!commit_ok) return ESP_FAIL;
    for (const auto& item:handles.at(h).pending) { nv[item.first]=item.second; ++writes; }
    handles.at(h).pending.clear();
    return ESP_OK;
}
inline void nvs_close(nvs_handle_t h) { handles.erase(h); }
'''

MODEM = r'''
#pragma once
#include "Arduino.h"
#include <cassert>
#include <string>
#include <vector>
struct PowerLoss {};
class Nbiot {
public:
    enum class CeregStatus : uint8_t {
        NOT_REGISTERED=0, REGISTERED_HOME=1, SEARCHING=2,
        REGISTRATION_DENIED=3, UNKNOWN=4, REGISTERED_ROAMING=5
    };
    enum class SelectionResult { OK, ERROR, UNCERTAIN };
    struct OperatorStatus { int8_t mode=-1; char plmn[7]{}; };
    CeregStatus registration=CeregStatus::REGISTERED_ROAMING;
    SelectionResult manual_result=SelectionResult::OK;
    uint8_t sim=11;
    int8_t mode=0;
    bool sim_ok=true, mode_ok=true, auto_works=true, crash=false, attach_on_select=false;
    bool swap_to_automatic=false;
    unsigned auto_writes=0, mode_reads=0, last_auto_read=0, readings_after_restore=0, reads_at_swap=0;
    std::string operator_id="00101";
    std::vector<std::string> selected;
    uint32_t start_ms=0, duration_ms=0;
    void setOperationWindow(uint32_t duration) { start_ms=millis(); duration_ms=duration; }
    uint32_t operationTimeLeft(uint32_t limit) const {
        if (!duration_ms) return limit;
        const uint32_t elapsed=millis()-start_ms;
        if (elapsed>=duration_ms) return 0;
        const uint32_t remaining=duration_ms-elapsed;
        return remaining<limit?remaining:limit;
    }
    bool operatorStatus(OperatorStatus& out) {
        if (!mode_ok) return false;
        ++mode_reads;
        if (mode==0) {
            last_auto_read=mode_reads;
            if (auto_writes) ++readings_after_restore;
        }
        out.mode=mode;
        std::strcpy(out.plmn,registered()?operator_id.c_str():"");
        return true;
    }
    bool servingPlmn(char out[7]) {
        if (!registered() || operator_id.empty()) return false;
        std::strcpy(out,operator_id.c_str());
        return true;
    }
    bool simFingerprint(uint8_t out[16]) {
        if (sim_ok) std::memset(out,sim,16);
        return sim_ok;
    }
    CeregStatus getCEREG() { return registration; }
    bool registered() const {
        return registration==CeregStatus::REGISTERED_ROAMING || registration==CeregStatus::REGISTERED_HOME;
    }
    SelectionResult selectOperator(const char* plmn) {
        if (!plmn) {
            assert(!duration_ms);
            ++auto_writes;
            if (auto_works) mode=0;
            return auto_works?SelectionResult::OK:SelectionResult::ERROR;
        }
        assert(mode==0 && mode_reads>0 && last_auto_read==mode_reads);
        selected.emplace_back(plmn);
        mode=1;
        if (crash) throw PowerLoss{};
        if (swap_to_automatic) {
            swap_to_automatic=false;
            reads_at_swap=mode_reads;
            sim=22;
            mode=0;
            operator_id="001023";
            registration=CeregStatus::REGISTERED_HOME;
        }
        if (attach_on_select) registration=CeregStatus::REGISTERED_ROAMING;
        return manual_result;
    }
};
'''

HARNESS = r'''
#include "operator_recovery.h"
#include "nbiot.h"
#include "nvs.h"
#include <cassert>
#include <string>
const uint8_t deployment[6]={1,2,3,4,5,6};
const uint8_t other_deployment[6]={10,20,30,40,50,60};
using Registration=Nbiot::CeregStatus;

bool resume(OperatorRecovery& policy,Nbiot& modem) {
    clock_ms+=125000;
    return policy.resume(modem);
}
void learn(OperatorRecovery& policy,Nbiot& modem) {
    assert(resume(policy,modem));
    policy.confirmedDelivery(modem,deployment);
    assert(writes>0);
    const auto stored=nv;
    const unsigned previous=writes;
    clock_ms+=60001;
    policy.confirmedDelivery(modem,deployment);
    assert(writes==previous && nv==stored);
}
void outage(OperatorRecovery& policy,Nbiot& modem) {
    modem.registration=Registration::SEARCHING;
    if (policy.onSearchTimeout(modem,deployment)) {
        assert(modem.mode==1 && modem.operationTimeLeft(166000)==166000);
        policy.finishTransportCheck(modem,true);
    }
}
int main(int argc,char** argv) {
    assert(argc==2);
    std::string scenario=argv[1];
    OperatorRecovery policy;
    Nbiot modem;
    if (scenario=="no_history") {
        assert(resume(policy,modem));
        outage(policy,modem);
        assert(writes==0 && modem.selected.empty() && !modem.auto_writes);
        return 0;
    }
    learn(policy,modem);
    if (scenario=="mqtt_failed" || scenario=="window_elapsed" || scenario=="reset_during_mqtt") {
        modem.attach_on_select=true;
        modem.registration=Registration::SEARCHING;
        if (scenario=="window_elapsed") clock_ms=UINT32_MAX-4000;
        assert(policy.onSearchTimeout(modem,deployment));
        assert(modem.mode==1 && modem.selected.size()==1 && !modem.auto_writes);
        const auto pending=nv;
        const unsigned previous=writes;
        policy.confirmedDelivery(modem,deployment);
        assert(writes==previous && nv==pending);
        if (scenario=="reset_during_mqtt") {
            modem.setOperationWindow(0);
            clock_ms=0;
            OperatorRecovery restarted;
            assert(restarted.waitBeforeUart());
            clock_ms=121000;
            assert(!restarted.waitBeforeUart() && restarted.resume(modem));
            outage(restarted,modem);
            assert(modem.mode==0 && modem.auto_writes==1 && modem.selected.size()==1);
            return 0;
        }
        if (scenario=="window_elapsed") {
            clock_ms+=166000;
            assert(modem.operationTimeLeft(1)==0);
        }
        policy.finishTransportCheck(modem,scenario=="window_elapsed");
        assert(modem.mode==0 && modem.auto_writes==1 && modem.operationTimeLeft(UINT32_MAX)==UINT32_MAX);
        outage(policy,modem);
        assert(modem.selected.size()==1);
        return 0;
    }
    if (scenario=="swap_to_automatic") {
        modem.swap_to_automatic=true;
        outage(policy,modem);
        assert(modem.sim==22 && modem.mode==0 && modem.auto_writes==0);
        assert(modem.selected.size()==1 && modem.selected[0]=="00101");
        assert(resume(policy,modem));
        assert(modem.auto_writes==0 && modem.last_auto_read>modem.reads_at_swap);
        outage(policy,modem);
        assert(modem.selected.size()==1);
        modem.registration=Registration::REGISTERED_HOME;
        policy.confirmedDelivery(modem,deployment);
        OperatorRecovery restarted;
        assert(resume(restarted,modem));
        outage(restarted,modem);
        assert(modem.selected.size()==2 && modem.selected.back()=="001023");
        assert(modem.mode==0 && modem.auto_writes==1 && modem.readings_after_restore>0);
        return 0;
    }
    if (scenario=="preflight") {
        for (auto reg : {Registration::REGISTERED_HOME,Registration::REGISTERED_ROAMING,
                         Registration::REGISTRATION_DENIED,Registration::UNKNOWN}) {
            modem.registration=reg;
            policy.onSearchTimeout(modem,deployment);
        }
        modem.registration=Registration::SEARCHING;
        policy.onSearchTimeout(modem,other_deployment);
        modem.sim=22;
        policy.onSearchTimeout(modem,deployment);
        modem.sim=11;
        modem.sim_ok=false;
        policy.onSearchTimeout(modem,deployment);
        modem.sim_ok=true;
        modem.mode=1;
        policy.onSearchTimeout(modem,deployment);
        modem.mode=0; modem.mode_ok=false;
        policy.onSearchTimeout(modem,deployment);
        assert(modem.selected.empty() && !modem.auto_writes);
        return 0;
    }
    if (scenario=="commit_failure") {
        commit_ok=false;
        outage(policy,modem);
        assert(modem.selected.empty() && !modem.auto_writes);
        return 0;
    }
    if (scenario=="restore_retry") {
        modem.auto_works=false;
        outage(policy,modem);
        assert(modem.mode==1 && modem.selected.size()==1 && modem.auto_writes==1);
        assert(!policy.resume(modem));
        assert(modem.auto_writes==1);
        modem.auto_works=true;
        clock_ms+=30001;
        assert(policy.resume(modem) && modem.mode==0 && modem.readings_after_restore>0);
        outage(policy,modem);
        assert(modem.selected.size()==1);
        return 0;
    }
    if (scenario=="reset" || scenario=="reset_new_sim") {
        modem.crash=true;
        try { outage(policy,modem); assert(false); } catch (const PowerLoss&) {}
        assert(modem.mode==1 && modem.selected.size()==1);
        modem.crash=false;
        modem.setOperationWindow(0);
        clock_ms=0;
        OperatorRecovery restarted;
        assert(restarted.waitBeforeUart());
        clock_ms=125000;
        assert(!restarted.waitBeforeUart());
        if (scenario=="reset_new_sim") {
            modem.sim=22;
            assert(resume(restarted,modem));
            assert(modem.mode==1 && modem.auto_writes==0 && modem.selected.size()==1);
            return 0;
        }
        assert(resume(restarted,modem));
        assert(modem.mode==0 && modem.auto_writes && modem.readings_after_restore>0);
        outage(restarted,modem);
        assert(modem.selected.size()==1);
        return 0;
    }
    if (scenario=="error") modem.manual_result=Nbiot::SelectionResult::ERROR;
    else if (scenario=="timeout") modem.manual_result=Nbiot::SelectionResult::UNCERTAIN;
    else {
        assert(scenario=="success" || scenario=="new_episode");
        modem.attach_on_select=true;
    }
    const unsigned started=clock_ms;
    outage(policy,modem);
    assert(modem.selected.size()==1 && modem.selected[0]=="00101");
    assert(modem.mode==0 && modem.auto_writes && modem.readings_after_restore>0);
    if (modem.attach_on_select) assert(clock_ms-started<10000);
    outage(policy,modem);
    OperatorRecovery restarted;
    assert(resume(restarted,modem));
    outage(restarted,modem);
    assert(modem.selected.size()==1);
    if (scenario=="new_episode") {
        modem.operator_id="001023";
        modem.registration=Registration::REGISTERED_HOME;
        restarted.confirmedDelivery(modem,deployment);
        outage(restarted,modem);
        assert(modem.selected.size()==2 && modem.selected[1]=="001023");
    }
}
'''

class OperatorRecoveryTests(unittest.TestCase):
    def test_state_persists_across_restart(self):
        compiler = shutil.which("clang++") or shutil.which("g++")
        self.assertIsNotNone(compiler)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "nodo" / "src"
            source.mkdir(parents=True)
            shared = root / "shared"
            shared.mkdir()
            for name in ("operator_recovery.cpp", "operator_recovery.h"):
                shutil.copyfile(SRC / name, source / name)
            (source / "nbiot.h").write_text(MODEM)
            (source / "Arduino.h").write_text(ARDUINO)
            (source / "nvs.h").write_text(NVS)
            (shared / "diagnostic_log.h").write_text(
                "#pragma once\nnamespace diag { inline void log(const char*, const char*, "
                "const char*, const char*, ...) {} }\n")
            harness = source / "test.cpp"
            harness.write_text(HARNESS)
            executable = root / "test"
            subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", str(source), str(harness), str(source / "operator_recovery.cpp"),
                            "-o", str(executable)], check=True)
            for scenario in ("no_history", "preflight", "commit_failure", "reset", "reset_new_sim", "swap_to_automatic",
                             "restore_retry", "success", "error", "timeout", "new_episode",
                             "mqtt_failed", "window_elapsed", "reset_during_mqtt"):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(executable), scenario], check=True)
