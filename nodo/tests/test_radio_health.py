"""Ejecuta la recuperación sin reinicio del host ni confirmaciones sin tráfico."""
from pathlib import Path
import subprocess
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1] / "src"


class RadioHealthTests(unittest.TestCase):
    def test_failed_reinit_retries_without_host_restart_and_requires_traffic(self):
        source = (SRC / "main.cpp").read_text()
        functions = ("startRadioLinkRecovery()", "recordRadioLinkRecovery()",
                     "radioHealthTick(uint32_t now)", "nodeHealthTick(uint32_t now)")
        body = ""
        for signature in functions:
            start = source.index(f"void {signature} {{")
            body += source[start:source.index("\n}", start) + 2] + "\n"
        stub = r'''
#include <cstdint>
#include <cassert>
#include "health.h"
namespace diag { template<class... T> void log(T...){} }
namespace nodeclock { uint32_t epoch=123; uint32_t epochNow(){return epoch;} }
int saves=0;
namespace health { bool readable=true; bool available(){return readable;} bool save(const Record&){++saves;return true;} }
bool g_lora_ready=true,g_trial_active=false,g_registered=true,g_health_sent=false;
uint8_t g_recov_level=0,g_health_tx_left=0;
uint32_t g_recov_step_ms=0,g_health_tx_ms=0,g_recovery_verify_ms=240000;
constexpr uint8_t kHealthRepeats=3;
constexpr uint32_t kHealthRepeatMs=60000;
constexpr uint32_t kExhaustedRetryMs=300000;
constexpr uint32_t kRadioStartupRetryMs=30000;
health::Record g_health;
struct {bool security_enabled=true;uint8_t security_key[16]={}; uint8_t modbus_debug=0;} g_cfg;
struct {bool hasParent(){return true;} uint8_t parentId(){return 255;} } mesh;
bool firmwareDownloadActive(){return false;}
uint16_t g_lora_seq=0;
void nextSeq(){++g_lora_seq;}
class LoraP2P {
public:
 enum class Status { OK };
 bool fault=true,rx_silent=false,ok=false,tx_suspended=false;int reinits=0,resets=0,security=0;
 uint32_t done=10,rx=20;
 bool radioFaulted(){return fault;} bool rxSilent(){return rx_silent;}
 bool transmissionSuspended(){return tx_suspended;}
 uint32_t txPsend(){return 15;}uint32_t txDone(){return done;}uint32_t rxValid(){return rx;}
 const char* muteWhy(){return "tx_completion_timeout";}int mutePending(){return 1;}
 int muteSinceDoneMs(){return 700;}int rxDiscarded(){return 0;}int rxMicFail(){return 0;}
 int rxStale(){return 0;}int rxResync(){return 0;}
 bool reinitRadio(){++reinits;return ok;}bool resetModule(){++resets;return ok;}
 bool lastProbeOk(){return ok;}bool lastProbeAttempted(){return true;}
 health::ResetOutcome lastResetOutcome(){return health::ResetOutcome::BootObserved;}
 void setSecurity(bool,const uint8_t*){++security;}
 template<class... T> Status sendNodeHealth(T...){return Status::OK;}
} lora;
const char* health::resetReasonName(uint8_t){return "";}
'''
        cases = r'''
int main(){
 radioHealthTick(1000);assert(!g_lora_ready && g_recov_level==1 && lora.reinits==1 && saves==1);
 radioHealthTick(1001);assert(lora.reinits==1 && lora.resets==0);
 g_lora_ready=true;lora.ok=true;g_recov_level=0;
 radioHealthTick(2000);assert(g_lora_ready && lora.reinits==2 && g_recov_level==1);
 lora.fault=false;radioHealthTick(242000);assert(g_recov_level==1);
 ++lora.done;radioHealthTick(243000);assert(g_recov_level==0 && g_health_tx_left==3);
 lora.fault=true;g_recov_level=1;radioHealthTick(244000);assert(lora.resets==1 && g_recov_level==2);
 assert(g_health.radio_recovery.attempted_at==123 && g_health.radio_recovery.verified_at==0);
 assert(g_health.radio_recovery.cause==health::RecoveryCause::TxCompletionTimeout);
 assert(g_health.radio_recovery.reset==health::ResetOutcome::BootObserved);
 auto reboot_count=g_health.reboots;
 radioHealthTick(244001);assert(g_recov_level==3 && g_health.reboots==reboot_count);
 auto attempts=lora.reinits;radioHealthTick(544000);assert(lora.reinits==attempts);
 radioHealthTick(544001);assert(lora.reinits==attempts+1 && g_health.reboots==reboot_count);
 lora.fault=false;g_health.last_fault=static_cast<uint8_t>(health::Fault::RX_SILENT);
 g_health.rx_valid=lora.rx;radioHealthTick(900000);assert(g_recov_level==3);
 ++lora.rx;nodeclock::epoch=900;radioHealthTick(900001);assert(g_recov_level==0);
 assert(g_health.radio_recovery.verified_at==900);
 assert(g_health.radio_observations.link_recovered_at==0 && g_health.radio_observations.link_recovery_pending);
 nodeclock::epoch=901;recordRadioLinkRecovery();
 assert(g_health.radio_observations.link_recovered_at==901 && !g_health.radio_observations.link_recovery_pending);
 nodeclock::epoch=902;recordRadioLinkRecovery();
 assert(g_health.radio_observations.link_recovered_at==901);
 g_recov_level=3;g_recov_step_ms=910000;lora.fault=true;lora.rx_silent=false;lora.tx_suspended=true;
 attempts=lora.reinits;
 radioHealthTick(939999);assert(lora.reinits==attempts);
 radioHealthTick(940000);assert(lora.reinits==attempts+1 && lora.resets==1 && g_health.reboots==reboot_count);
 radioHealthTick(969999);assert(lora.reinits==attempts+1);
 // Aun con recuperación repetida, se mantiene el intervalo incluso al envolver el reloj.
 health::readable=false;
 nodeHealthTick(UINT32_MAX-500);assert(!g_lora_seq);
 health::readable=true;
 nodeHealthTick(UINT32_MAX-500);assert(g_lora_seq==1);
 startRadioLinkRecovery();nodeHealthTick(0);assert(g_lora_seq==1);
 recordRadioLinkRecovery();nodeHealthTick(59498);assert(g_lora_seq==1);
 nodeHealthTick(59499);assert(g_lora_seq==2);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "test.cpp").write_text(stub + body + cases)
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", str(SRC), str(path / "test.cpp"), "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)


if __name__ == "__main__":
    unittest.main()
