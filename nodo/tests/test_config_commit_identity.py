"""Comprueba la identidad efectiva antes de escribir una configuración remota."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_write_commands import ARDUINO, SRC
from test_remote_config import ARDUINO_JSON


HARNESS = r'''
#include <Arduino.h>
#include <cassert>
#include <memory>
#include <new>
#include "remote_config.h"
#include "remote_config_backup.h"
#include "config.h"
#include "cfgota.h"
#include "configstore.h"
#include "device_identity.h"
#include "protocol.h"
uint64_t clock_us=0;
cfg::Config g_cfg,candidate;
const char* prepareConfigSamples(uint8_t) { return nullptr; }
bool known=true,cellular=true,parsed=true;
unsigned writes=0,pending=0,reboots=0,resets=0;
uint32_t current_epoch=1000,pending_at=0;
uint8_t verdict=255;
std::string result_detail,pending_text,applied_text;
namespace cfg {
bool load(const char*,Config& out,char* err,size_t n){out=candidate;if(!parsed)snprintf(err,n,"invalid config");return parsed;}
}
namespace deviceid {
bool ready(){return true;}
bool deployment(uint8_t* uid){memset(uid,0xAB,6);return known;}
bool gateway(uint8_t* uid){memset(uid,0xCD,6);return true;}
bool parse(const char*,size_t,uint8_t*){return false;}
void text(const uint8_t* bytes,size_t n,char* out){for(size_t i=0;i<n;++i)snprintf(out+2*i,3,"%02x",bytes[i]);}
}
namespace remotebackup {bool authorizeCommit(const Device&,const uint8_t*,size_t){return false;}}
namespace cfgota {
Result verify(uint32_t,uint16_t,const uint8_t*,const char*& text,size_t& n){text=R"({"transport":{"nbiot":{}}})";n=strlen(text);return Result::APPLIED;}
void reset(){++resets;}
}
namespace configstore {
bool awaitingUsbConfirmation(){return false;}
bool usbBackupPending(){return false;}
bool remotePending(){return false;}
const char* saveRemoteCandidate(const char*,size_t,const uint8_t*,const uint8_t*,uint8_t,bool,uint32_t,bool&){return "unexpected tracked commit";}
const char* applyRemotePending(bool&){return "unexpected tracked commit";}
bool trialPending(){return false;}
bool writePending(const char* text,size_t length,uint32_t at){++pending;pending_text.assign(text,length);pending_at=at;return true;}
uint32_t pendingAt(){return pending_at;}
void clearPending(){pending_at=0;pending_text.clear();}
char* readPending(size_t& length){length=pending_text.size();return strdup(pending_text.c_str());}
}
namespace nodeclock {bool synced(){return true;}uint32_t epochNow(){return current_epoch;}}
namespace diag {template<class... T>void log(T...){} }
struct LoraP2P {struct RxFrame{uint8_t dest_id=1,origin_id=255;size_t payload_length=42;uint8_t payload[184]={};};};
void relayDownlink(const LoraP2P::RxFrame&,const char*){}
bool g_config_cellular_dispatch=true;
uint8_t g_config_path_count=2;
uint32_t g_config_reply_ticket=0;
bool configCellularActive(){return cellular;}
bool configCellularReply(uint8_t,const uint8_t* data,size_t n){verdict=data[4];result_detail.assign((const char*)data+5,n-5);return true;}
struct {void sendConfigResult(uint16_t,uint8_t,uint32_t,uint8_t result,const char* text){verdict=result;result_detail=text;}}lora;
struct {uint8_t parentId(){return 255;}}mesh;
struct {uint32_t lastMessagePublished(){return 0;}}nbsvc;
struct {void restart(){++reboots;}}ESP;
uint16_t g_lora_seq=0;void nextSeq(){++g_lora_seq;}
cfgota::Result applyConfig(const char* config,size_t len,char* text,size_t n){++writes;applied_text.assign(config,len);snprintf(text,n,"applied");return cfgota::Result::APPLIED;}
// HANDLER
void run(bool accepted,uint32_t apply_at=0){
 const unsigned before=writes,deferred=pending,boots=reboots;
 LoraP2P::RxFrame frame;memcpy(frame.payload+38,&apply_at,4);
 handleConfigCommit(frame);
 assert(verdict==uint8_t(accepted?cfgota::Result::APPLIED:cfgota::Result::INVALID));
 assert(writes==before+(accepted&&!apply_at));
 assert(pending==deferred+(accepted&&apply_at!=0));
 assert(reboots==boots+(accepted&&!apply_at));
 if(!accepted&&parsed)assert(result_detail=="physical identity changes require USB");
}
int main(){
 g_cfg.node_id=1;candidate.node_id=1;
 // El despliegue efectivo sigue siendo válido aunque la raíz de radio tenga otro UID.
 assert(g_cfg.deployment_id[0]==0);strcpy(candidate.deployment_id,"abababababab");
 run(true);run(true,1200);cellular=false;run(true);run(true,1200);cellular=true;
 strcpy(candidate.deployment_id,"cdcdcdcdcdcd");run(false);run(false,1200);
 strcpy(candidate.deployment_id,"abababababab");candidate.node_id=2;run(false);candidate.node_id=1;
 candidate.deployment_id[0]=0;run(false);
 strcpy(candidate.deployment_id,"abababababab");known=false;run(false);known=true;
 strcpy(g_cfg.deployment_id,"abababababab");run(true);
 strcpy(candidate.deployment_id,"cdcdcdcdcdcd");run(false);
 parsed=false;run(false);
 assert(resets==12);
 parsed=true;strcpy(candidate.deployment_id,"abababababab");
 strcpy(g_cfg.apn_pass,"previous-secret");run(true,1200);
 assert(pending_text.find("previous-secret")==std::string::npos);
 strcpy(g_cfg.apn_pass,"current-secret");current_epoch=1200;clock_us=2000000;
 pendingTick();
 assert(pending_at==0 && applied_text.find("current-secret")!=std::string::npos);
 assert(applied_text.find("previous-secret")==std::string::npos);
 puts("OK: stable deployment accepted; radio root UID, address changes, missing association and invalid config rejected before writes");
}
'''


class ConfigCommitIdentityTests(unittest.TestCase):
    @unittest.skipUnless((ARDUINO_JSON / 'ArduinoJson.h').is_file(), 'ArduinoJson de PlatformIO no disponible')
    def test_real_commit_preserves_effective_identity(self):
        source = (SRC/'main.cpp').read_text()
        handler = source[source.index('using RemoteConfigText'):
                         source.index('// ----- Lectura del config por LoRa')]
        with tempfile.TemporaryDirectory(prefix='modulinkr-config-identity-') as tmp:
            root = Path(tmp)
            arduino = ARDUINO.replace('struct Console {', 'struct Console { void flush(){}')
            (root/'Arduino.h').write_text(arduino)
            (root/'test.cpp').write_text(HARNESS.replace('// HANDLER', handler))
            subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-Werror',
                            '-I',tmp,'-I',str(SRC),'-I',str(ARDUINO_JSON),str(root/'test.cpp'),
                            '-o',str(root/'test')],check=True)
            subprocess.run([str(root/'test')],check=True)


if __name__ == '__main__':
    unittest.main()
