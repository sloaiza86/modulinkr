"""Recepción FW_BCAST e instalación real con flash y sistema de archivos simulados."""
from pathlib import Path
import subprocess
import os
from firmware_test_runtime import RUNTIME, release_fixture
from test_ota_coexistence import function
import tempfile
import unittest

NODE = Path(__file__).resolve().parents[1]
JSON = Path(os.environ.get('ARDUINOJSON_INCLUDE', str(NODE / '.pio/libdeps/atom-lite/ArduinoJson/src')))


class FirmwareTransportTests(unittest.TestCase):
    def test_receive_resume_verify_install_and_rollback(self):
        self.assertTrue((JSON / 'ArduinoJson.h').is_file(), 'Falta la dependencia ArduinoJson del proyecto')
        runtime = RUNTIME
        test = r'''
#include "runtime.h"
#include "fwota.h"
#include "fwbcast.h"
#include "release_image.h"
bool radio_ready=true;int prepare_calls=0;
bool prepare(){++prepare_calls;return radio_ready;}
bool g_registered=false, g_fw_trial_active=false, g_fw_trial_probe_pending=false;
uint32_t g_fw_trial_start=0,g_firmware_trial_ms=60000;
struct { uint8_t node_id=3; } g_cfg;
struct { unsigned fw_confirms=0; } g_health;
namespace fwnet { bool cellularContact(){return false;} }
namespace health { void save(decltype(g_health)&){} }
namespace diag {template<class... T> void log(T...){}}
void delay(unsigned){}
const char* prepareConfigSamples(uint8_t node){assert(node==g_cfg.node_id);return prepare() ? nullptr : "pending_samples_save_failed";}
// TRIAL
int main(int argc, char** argv){
 if(argc==2){
  image_state=ESP_OTA_IMG_PENDING_VERIFY;
  assert(fwota::pendingVerify());
  const std::string mode=argv[1];
  if(mode=="without_ota_state"){
   for(int status:{ESP_ERR_NOT_FOUND, ESP_ERR_NOT_SUPPORTED}){
    state_query_status=status;g_fw_trial_probe_pending=true;
    fwTrialTick(1000);
    if(confirm_calls || rollback_calls || g_fw_trial_probe_pending || g_fw_trial_active)return 1;
    if(fwota::confirmRunning())return 1;
   }
   return 0;
  }
  if(mode=="rollback_pending"){
   g_fw_trial_active=true;
   radio_ready=false;
   fwTrialTick(60000);
   if(rollback_calls || prepare_calls!=1)return 1;
   radio_ready=true;
   fwTrialTick(62000);
   if(rollback_calls || prepare_calls!=1)return 1;
   fwTrialTick(65000);
   return rollback_calls!=1 || prepare_calls!=2;
  }
  if(mode=="probe_retry"){
   state_query_failed=true;g_registered=true;g_fw_trial_probe_pending=true;
   fwTrialTick(1000);
   if(confirm_calls || rollback_calls || !g_fw_trial_probe_pending)return 1;
   state_query_failed=false;fwTrialTick(6000);
   return confirm_calls!=1 || g_fw_trial_active || g_fw_trial_probe_pending || g_health.fw_confirms!=1;
  }
  if(mode=="report_read_error" || mode=="report_corrupt"){
   uint8_t digest[32]={};
   fwota::beginReport();
   assert(fwota::record(90,digest,fwota::Phase::VERIFY,fwota::Cause::VERIFIED));
   const auto previous=files["/fwreport.json"];
   if(mode=="report_read_error")fs_read_fail=true;
   else files["/fwreport.json"]="{}";
   const auto expected=files["/fwreport.json"];
   fwota::beginReport();
   fs_read_fail=false;
   if(fwota::record(91,digest,fwota::Phase::BOOT,fwota::Cause::INSTALLING))return 1;
   if(files["/fwreport.json"]!=expected)return 1;
   files["/fwreport.json"]=previous;
   fwota::beginReport();
   return fwota::report().xfer!=90 || !fwota::report().pending;
  }
  if(mode=="rollback_error"){
   rollback_failed=true;
   const bool reverted=fwota::rollbackRunning();
   return reverted || rollback_calls!=1 || !fwota::pendingVerify();
  }
  if(mode=="query_error") state_query_failed=true;
  else if(mode=="missing_partition") running_partition=nullptr;
  else return 2;
  const bool confirmed=fwota::confirmRunning();
  state_query_failed=false;
  running_partition=&partition;
  return confirmed || confirm_calls!=0 || !fwota::pendingVerify();
 }
 std::vector<uint8_t> image(std::begin(release_image),std::end(release_image));
 uint8_t sha[32];if(!SHA256(image.data(),image.size(),sha))return 1;
 fwota::beginReport();
 assert(fwota::record(41,sha,fwota::Phase::RECEIVE,fwota::Cause::RECEIVE_IDLE,2,3));
 auto report_id=fwota::report().id;
 fwota::beginReport();
 assert(fwota::report().pending && fwota::report().id==report_id && fwota::report().missing==2);
 assert(!fwota::acknowledge(report_id+1,41));
 assert(!fwota::acknowledge(report_id,42));
 assert(fwota::acknowledge(report_id,41));
 fwota::beginReport();assert(!fwota::report().pending);
 fwota::begin();fwbcast::begin("0.0.68");
 assert(fwota::install(42,sha,prepare)==fwota::Result::NO_IMAGE);
 assert(fwbcast::onOffer(42,image.size(),sha,"0.0.69",3,1)==fwbcast::Offer::ACCEPTED);
 fwbcast::onData(42,2,image.data()+320,160);
 fwbcast::onData(42,0,image.data(),160);
 fwbcast::closeBlock();
 assert(fwbcast::missing()==1);
 assert(fwbcast::onOffer(42,image.size(),sha,"0.0.69",3,1)==fwbcast::Offer::ACCEPTED);
 assert(fwbcast::missing()==1);
 assert(fwbcast::receiving(1001));
 assert(!fwbcast::receiving(31001));
 fwbcast::expireIfIdle(601001);
 assert(!fwbcast::receiving(1001));
 assert(fwota::report().cause==fwota::Cause::RECEIVE_IDLE && fwota::report().missing==1);
 uint8_t map=0;assert(fwbcast::mapPart(0,&map,1)==1 && map==5);
 assert(fwota::install(42,sha,prepare)==fwota::Result::NO_IMAGE);
 fwbcast::begin("0.0.68");assert(fwbcast::missing()==1);
 assert(!fwbcast::receiving(1001));
 fwbcast::onData(42,1,image.data()+160,160);fwbcast::closeBlock();
 assert(fwbcast::complete());assert(fwota::verify());
 assert(fwota::report().cause==fwota::Cause::VERIFIED);
 assert(std::equal(image.begin(),image.end(),flash.begin()));
 const auto complete_record=files.at("/fwota.json");
 fwota::begin();assert(fwota::install(43,sha,prepare)==fwota::Result::NO_IMAGE);
 uint8_t wrong[32]={};assert(fwota::install(42,wrong,prepare)==fwota::Result::SHA_MISMATCH);
 flash[13]^=1;assert(fwota::install(42,sha,prepare)==fwota::Result::SHA_MISMATCH);assert(boot_calls==0);
 assert(prepare_calls==0);
 flash[13]^=1;
 assert(fwota::install(42,sha,nullptr)==fwota::Result::RADIO_NOT_READY);
 radio_ready=false;assert(fwota::install(42,sha,prepare)==fwota::Result::RADIO_NOT_READY);
 assert(fwota::report().cause==fwota::Cause::RADIO_NOT_READY && boot_calls==0);
 assert(files.at("/fwota.json")==complete_record && fwbcast::complete());
 fwota::beginReport();assert(fwota::report().pending && fwota::report().cause==fwota::Cause::RADIO_NOT_READY);
 radio_ready=true;boot_ok=false;assert(fwota::install(42,sha,prepare)==fwota::Result::SET_FAILED);
 boot_ok=true;assert(fwota::install(42,sha,prepare)==fwota::Result::INSTALLING);
 assert(files.at("/fwota.json")=="{\"xfer\":0}");
 fwota::begin();assert(fwota::install(42,sha,prepare)==fwota::Result::NO_IMAGE);
 files["/fwota.json"]=complete_record;fwota::begin();assert(fwota::install(42,sha,prepare)==fwota::Result::INSTALLING);
 files["/fwota.json"]="{\"xfer\":42,\"total\":480,\"flushed\":160,\"ready\":false}";
 fwota::begin();assert(fwota::install(42,sha,prepare)==fwota::Result::NO_IMAGE);
 assert(files.at("/fwota.json")=="{\"xfer\":0}");
 image_state=ESP_OTA_IMG_PENDING_VERIFY;assert(fwota::pendingVerify());
 assert(fwota::confirmRunning() && confirm_calls==1 && !fwota::pendingVerify());
 image_state=ESP_OTA_IMG_PENDING_VERIFY;assert(fwota::rollbackRunning() && rollback_calls==1);
 fwbcast::reset();
 assert(fwbcast::onOffer(77,image.size(),sha,"0.0.71",3,1)==fwbcast::Offer::ACCEPTED);
 fwbcast::onData(77,0,image.data(),160);fwbcast::closeBlock();
 assert(fwbcast::missing()==2);
 uint8_t other_sha[32];memcpy(other_sha,sha,32);other_sha[7]^=1;
 assert(fwbcast::onOffer(77,image.size(),other_sha,"0.0.71",3,1)==fwbcast::Offer::ACCEPTED);
 assert(fwbcast::missing()==3);
 fwbcast::onData(77,0,image.data(),160);fwbcast::closeBlock();
 assert(fwbcast::onOffer(77,320,other_sha,"0.0.71",3,1)==fwbcast::Offer::ACCEPTED);
 assert(fwbcast::missing()==2 && fwbcast::totalFrags()==2);
 write_fail=true;fwbcast::onData(77,0,image.data(),160);write_fail=false;
 assert(fwota::report().cause==fwota::Cause::FLASH_WRITE);
 erase_fail=true;
 assert(fwbcast::onOffer(78,320,sha,"0.0.71",3,1)==fwbcast::Offer::ERROR);
 assert(fwota::report().cause==fwota::Cause::FLASH_ERASE);erase_fail=false;
 fs_fail=true;
 assert(!fwota::record(90,sha,fwota::Phase::RECEIVE,fwota::Cause::STORAGE));
 assert(!fwota::record(90,sha,fwota::Phase::RECEIVE,fwota::Cause::STORAGE));
 fs_fail=false;assert(fwota::record(90,sha,fwota::Phase::RECEIVE,fwota::Cause::STORAGE));
 fwota::beginReport();assert(fwota::report().xfer==90 && fwota::report().pending);
 assert(fwbcast::onOffer(91,image.size(),sha,"0.0.71",3,1)==fwbcast::Offer::ACCEPTED);
 for(int i=0;i<3;++i)fwbcast::onData(91,i,image.data()+i*160,160);
 assert(fwota::install(91,sha,prepare)==fwota::Result::INSTALLING);
 partition.label="ota_0";
 assert(fwota::beginReport());
 assert(fwota::report().cause==fwota::Cause::PREVIOUS_IMAGE && fwota::report().xfer==91);
 assert(!fwota::beginReport());
 for(auto cause:{fwota::Cause::CONFIRM_FAILED,fwota::Cause::TRIAL_TIMEOUT}){
  assert(fwota::record(91,sha,fwota::Phase::BOOT,cause));
  assert(fwota::beginReport());
  assert(!fwota::beginReport());
 }

 // La integridad del transporte puede ser correcta aunque falle la firma.
 fwbcast::reset();fwota::begin();
 image[13]^=1;if(!SHA256(image.data(),image.size(),sha))return 1;
 assert(fwbcast::onOffer(92,image.size(),sha,"0.0.72",3,1)==fwbcast::Offer::ACCEPTED);
 for(int i=0;i<3;++i)fwbcast::onData(92,i,image.data()+i*160,160);
 assert(fwota::report().cause==fwota::Cause::SIGNATURE_INVALID);
 assert(!fwota::selectSource(image.size(),sha));
 const int previous_boots=boot_calls;
 assert(fwota::install(92,sha,prepare)==fwota::Result::NO_IMAGE);
 assert(boot_calls==previous_boots);
}


'''
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'runtime.h').write_text(runtime)
            for header in ['Arduino.h', 'LittleFS.h', 'esp_partition.h', 'esp_ota_ops.h', 'esp_timer.h', 'mbedtls/md.h']:
                path = root / header
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('#include "runtime.h"\n')
            sign, crypto_flags = release_fixture(root)
            image = sign(bytes(index % 251 for index in range(412)))
            (root / 'release_image.h').write_text('constexpr uint8_t release_image[] = {'
                                                 + ','.join(str(byte) for byte in image) + '};\n')
            source = (NODE / 'src/main.cpp').read_text()
            trial = function(source, 'void fwTrialTick(uint32_t now)')
            (root / 'test.cpp').write_text(test.replace('// TRIAL', trial))
            exe = root / 'firmware_test'
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-Wno-deprecated-declarations', '-I', str(root), '-I', str(JSON),
                            '-I', str(NODE / 'src'), str(root / 'test.cpp'),
                            str(NODE / 'src/fwota.cpp'), str(NODE / 'src/fwbcast.cpp'),
                            *crypto_flags, '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
            for mode in ('query_error', 'missing_partition', 'rollback_error', 'probe_retry', 'without_ota_state',
                         'rollback_pending', 'report_read_error', 'report_corrupt'):
                with self.subTest(mode=mode):
                    self.assertEqual(subprocess.run([str(exe), mode]).returncode, 0)


if __name__ == '__main__':
    unittest.main()
