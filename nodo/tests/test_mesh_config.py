"""Ejecuta el transporte de configuración con NB-IoT y relés simulados."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from identity_fixture import CPP as IDENTITY_CPP
from test_write_commands import SRC, ARDUINO
from test_write_routing import HARNESS

BACKUP_QUERY_STUBS = r'''
#include "remote_config_backup.h"
bool allow_backup_query = false;
bool remoteBackupDevice(remotebackup::Device&){return allow_backup_query;}
void mbedtls_platform_zeroize(void* data,size_t n){std::memset(data,0,n);}
namespace remotebackup {
bool authenticateQuery(const Device&,const uint8_t* payload,size_t size,Query& query,Key&){
    if (!allow_backup_query || !isQueryLength(size) || payload[8+kOperationBytes+kChallengeBytes]!=3) return false;
    query.action=Action::RecoveryIdentity;
    return true;
}
}
'''

class MeshConfigTests(unittest.TestCase):
    def test_cellular_dispatch_route_reverse_and_identity(self):
        source=(SRC/'main.cpp').read_text()
        globals_=source[source.index('uint8_t g_config_path[16]'):source.index('// ----- Canal de configuración remota')]
        handlers=source[source.index('void dispatchCellularConfig('):source.index('void publishRawFragment(')]
        prefix=HARNESS[:HARNESS.index('bool incomingCellularConfig(')]
        prefix=prefix[:prefix.index('struct {int count()')] + prefix[prefix.index('ModbusRTU modbus;'):]
        prefix=prefix.replace('struct LoraP2P {struct RxFrame','struct LoraP2P {enum class Status {OK}; struct RxFrame')
        prefix=prefix.replace('const uint8_t*,size_t)', 'const uint8_t*,size_t,uint8_t=0)')
        prefix=prefix.replace(' void sendRoute(', ' LoraP2P::Status sendRoute(').replace('last_type=type;}','last_type=type;return LoraP2P::Status::OK;}')
        prefix=prefix.replace('bool publishMessage(const char* topic,const char* p)',
                              'bool ready(){return true;} bool publishMessage(const char* topic,const char* p,uint32_t* = nullptr)')
        prefix+='''
uint32_t g_cfgread_mask=0; int dispatched=0; uint8_t dispatched_type=0;
void handleConfigPush(const LoraP2P::RxFrame&){++dispatched;dispatched_type=0x13;}
void handleConfigCommit(const LoraP2P::RxFrame&){++dispatched;dispatched_type=0x15;}
void handleConfigGet(const LoraP2P::RxFrame&){++dispatched;dispatched_type=0x17;}
'''
        main=r'''
int main(){
 g_cfg.node_id=3;g_cfg.super_node=true;g_cfg.relay_enabled=true;
 const char* valid="{\"schema_version\":\"4.0\",\"deployment_id\":\"ffffffffffff\",\"destination_uid\":\"010101010101\",\"target_uid\":\"010101010101\",\"kind\":\"config\",\"expires\":1300,\"frame_type\":23,\"path\":[3],\"body\":\"0100000000000000\"}";
 JsonDocument doc;assert(!deserializeJson(doc,valid));assert(incomingCellularConfig(doc));
 assert(dispatched==1&&dispatched_type==0x17&&g_config_path_count==1);
 uint8_t reply[9]={1,0,0,0,1,1,0,0,0};assert(configCellularReply(0x14,reply,9));
 JsonDocument result;assert(!deserializeJson(result,published));
 assert(result["kind"]=="config"&&result["origin"]==3&&result["frame_type"]==20);
 doc["destination_uid"]="020202020202";assert(incomingCellularConfig(doc));assert(dispatched==1);
 doc["destination_uid"]="010101010101";doc["expires"]=900;incomingCellularConfig(doc);assert(dispatched==1);
 doc["expires"]=1300;doc["path"].to<JsonArray>().add(3);doc["path"].add(2);doc["path"].add(1);
 incomingCellularConfig(doc);assert(last_hop==2&&last_dest==1&&last_type==0x2E);
 g_cfg.node_id=2; LoraP2P::RxFrame frame;frame.hop_dst=2;frame.hop_src=3;frame.origin_id=3;frame.dest_id=1;
 frame.frame_type=0x2E;frame.payload_length=13;uint8_t payload[]={3,3,2,1,23,1,0,0,0,0,0,0,0};memcpy(frame.payload,payload,13);
 handleConfigRoute(frame);assert(forwarded==1&&last_hop==1);
 frame.hop_src=1;handleConfigRoute(frame);assert(forwarded==1);
 g_cfg.node_id=1;frame.hop_dst=1;frame.hop_src=2;g_config_path_count=0;
 handleConfigRoute(frame);assert(dispatched==2&&g_config_path_count==3);
 assert(configCellularReply(0x14,reply,9));assert(last_hop==2&&last_dest==3&&last_type==0x2F);
 g_config_path_count=0;
 uint8_t recovery[remotebackup::kRecoveryQueryBytes]={7};
 recovery[remotebackup::kQueryFieldsBytes-1]=3;
 const uint8_t direct[]={1};
 dispatchCellularConfig(protocol::kFrameConfigGet,recovery,sizeof(recovery),direct,1);
 assert(dispatched==2&&g_config_path_count==0);
 allow_backup_query=true;
 dispatchCellularConfig(protocol::kFrameConfigGet,recovery,sizeof(recovery),direct,1);
 assert(dispatched==3&&dispatched_type==protocol::kFrameConfigGet&&g_config_path_count==1);
}
'''
        library=SRC.parent/'.pio/libdeps/atom-lite/ArduinoJson/src'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'Arduino.h').write_text(ARDUINO)
            (root/'test.cpp').write_text(IDENTITY_CPP+prefix+BACKUP_QUERY_STUBS+globals_+handlers+main)
            subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-I',tmp,'-I',str(SRC),'-I',str(library),str(root/'test.cpp'),'-o',str(root/'test')],check=True)
            subprocess.run([str(root/'test')],check=True)

class ConfigReadSizeTests(unittest.TestCase):
    def run_read(self, scenario):
        from test_remote_config import ARDUINO_JSON
        if not (ARDUINO_JSON / 'ArduinoJson.h').is_file():
            self.skipTest('ArduinoJson de PlatformIO no disponible')
        source=(SRC/'main.cpp').read_text()
        methods=source[source.index('constexpr uint32_t kCfgReadFragBytes'):source.index('// ----- Ventana de silencio')]
        harness=r'''
#include <Arduino.h>
#include <cstdlib>
#include <cassert>
#include <vector>
#include "protocol.h"
#include "remote_config.h"
uint64_t clock_us=1000000;
namespace diag {template<class...T>void log(T...){} }
namespace cfgota {enum class Result:uint8_t{TOO_BIG=6};}
struct {uint8_t node_id=1;}g_cfg;
bool cellular=false,g_lora_ready=true,g_config_cellular_dispatch=true;
uint8_t g_config_path_count=0,last_type=0;size_t read_size=0,sent_bytes=0;
uint8_t source_seed=0;
namespace configstore {
char* read(size_t& length) {
    length=read_size;
    const std::string prefix=R"({"transport":{},"text":")", suffix=R"("})";
    const std::string text=prefix+std::string(length-prefix.size()-suffix.size(), char('a'+source_seed%26))+suffix;
    char* data=static_cast<char*>(malloc(length));
    memcpy(data,text.data(),length);
    return data;
}
}
struct LoraP2P {enum class Status{OK};struct RxFrame{uint8_t dest_id=1,origin_id=255,payload_length=8;uint8_t payload[184]={};};};
struct Radio {
 unsigned sends=0;
 uint8_t last_index=0;
 uint16_t last_offset=0;
 std::vector<uint8_t> last_data;
 LoraP2P::Status sendConfigData(uint16_t,uint8_t,uint32_t,uint8_t index,uint8_t,uint16_t offset,
                                const uint8_t* data,uint8_t len) {
     ++sends;
     last_index=index;
     last_offset=offset;
     sent_bytes=len;
     last_data.assign(data,data+len);
     return LoraP2P::Status::OK;
 }
 void sendConfigResult(uint16_t,uint8_t,uint32_t,uint8_t,const char*){last_type=0x16;}
 uint32_t lastFrameAirtimeMs(){return 10;}
}lora;
struct {bool hasParent(){return true;}uint8_t parentId(){return 255;}}mesh;
uint16_t g_lora_seq=0;void nextSeq(){++g_lora_seq;}
void relayDownlink(const LoraP2P::RxFrame&,const char*){}
bool configCellularActive(){return cellular&&g_config_path_count;}
bool configCellularReply(uint8_t type,const uint8_t*,size_t len){last_type=type;sent_bytes=len;return true;}
''' + BACKUP_QUERY_STUBS + r'''
namespace remotebackup {
uint32_t keyRevision(){return 0;}
bool sameQuery(const Query&,const Query&){return false;}
char* sealResponse(const Device&,const Query& query,const Key&,size_t& length){
    assert(query.action==Action::RecoveryIdentity);
    length=130;
    auto* response=static_cast<char*>(malloc(length));
    assert(response);
    memset(response,0x71,length);
    return response;
}
}
// METHODS
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'Arduino.h').write_text(ARDUINO)
            (root/'test.cpp').write_text(harness.replace('// METHODS',methods)+'\nint main(){\n'+scenario+'\n}\n')
            subprocess.run(['clang++','-std=c++17','-I',tmp,'-I',str(SRC),'-I',str(ARDUINO_JSON),
                            str(root/'test.cpp'),'-o',str(root/'test')],check=True)
            subprocess.run([str(root/'test')],check=True)

    def test_real_read_fragment_size_and_explicit_oversize_result(self):
        self.run_read(r'''
 LoraP2P::RxFrame frame;uint32_t req=1;memcpy(frame.payload,&req,4);
 read_size=5000;handleConfigGet(frame);assert(g_cfgread_total==29);cfgReadTick(1000);assert(sent_bytes==176);cfgReadRelease();
 cellular=true;g_config_path_count=1;read_size=4096;++req;memcpy(frame.payload,&req,4);
 handleConfigGet(frame);assert(g_cfgread_total==29);cfgReadTick(2000);assert(last_type==0x18&&sent_bytes==152);
 for (unsigned i=1; i<29; ++i) {
     assert(configReadSending());
     cfgReadTick(2000+i*1000);
 }
 assert(!configReadSending()&&g_cfgread_buf==nullptr&&g_cfgread_req==0&&g_config_path_count==0);
 g_config_path_count=1;read_size=5000;++req;memcpy(frame.payload,&req,4);handleConfigGet(frame);
 assert(last_type==0x16&&g_cfgread_req==0&&g_config_path_count==0);
''')

    def test_completed_lora_read_only_blocks_again_while_repairing_original_bytes(self):
        self.run_read(r'''
 LoraP2P::RxFrame frame;
 const uint32_t request_id=58;
 memcpy(frame.payload,&request_id,sizeof(request_id));
 read_size=200;
 handleConfigGet(frame);
 assert(configReadSending() && g_cfgread_mask==3);
 cfgReadTick(1000);
 assert(configReadSending() && lora.last_index==0 && lora.last_data.size()==176);
 cfgReadTick(1100);
 assert(!configReadSending() && g_cfgread_mask==0 && g_cfgread_req==request_id && g_cfgread_buf);
 assert(lora.sends==2 && lora.last_index==1 && lora.last_offset==176 && lora.last_data.size()==24);
 const auto original=lora.last_data;

 source_seed=42;
 uint32_t received=1;
 memcpy(frame.payload+4,&received,sizeof(received));
 handleConfigGet(frame);
 assert(configReadSending() && g_cfgread_mask==2);
 cfgReadTick(1200);
 assert(lora.sends==3 && lora.last_index==1 && lora.last_offset==176 && lora.last_data==original);
 assert(!configReadSending() && g_cfgread_mask==0 && g_cfgread_req==request_id);
 received=3;
 memcpy(frame.payload+4,&received,sizeof(received));
 handleConfigGet(frame);
 cfgReadTick(1300);
 assert(!configReadSending() && lora.sends==3);
 cfgReadRelease();
''')

    def test_sealed_recovery_identity_requires_gateway_and_fits_in_one_fragment(self):
        self.run_read(r'''
 LoraP2P::RxFrame frame;
 frame.payload_length=remotebackup::kRecoveryQueryBytes;
 frame.payload[0]=1;
 frame.payload[8+remotebackup::kOperationBytes+remotebackup::kChallengeBytes]=3;
 handleConfigGet(frame);
 assert(!configReadSending() && !g_cfgread_buf);
 allow_backup_query=true;
 frame.origin_id=2;
 handleConfigGet(frame);
 assert(!configReadSending() && !g_cfgread_buf);
 frame.origin_id=protocol::kAddrGateway;
 handleConfigGet(frame);
 assert(configReadSending() && g_cfgread_sealed && g_cfgread_total==1);
 cfgReadTick(1000);
 assert(!configReadSending() && lora.sends==1 && lora.last_index==0 && lora.last_offset==0 && sent_bytes==130);
 cfgReadRelease();

 cellular=true;
 g_config_path_count=1;
 ++frame.payload[0];
 handleConfigGet(frame);
 assert(configReadSending() && g_cfgread_sealed && g_cfgread_total==1);
 cfgReadTick(2000);
 assert(!configReadSending() && lora.sends==1 && last_type==protocol::kFrameConfigData && sent_bytes==138);
 cfgReadRelease();
''')
