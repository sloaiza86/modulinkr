"""Comprueba la continuidad del índice solo después de recuperar el mismo relé autenticado."""
import unittest
from unittest.mock import patch

import test_register_fragmentation as native
from test_tx_ack_timing import function


CASES = r'''
 }else if(mode.rfind("resume_",0)==0){
  const std::string name=mode.substr(7); const uint8_t parent=2;
  lora.sf_=name=="fast"?7:12; lora.bw_khz_=125; lora.cr_index_=0;
  if(name=="clear") lora.sec_enabled_=false;
  mesh.parent=parent; g_cfg.beacon_timeout_ms=90000;
  memset(deviceid::currentStamp().catalog,0xa5,8);
  if(name=="unknown")deviceid::available=false;
  const uint32_t base=name=="wrap"?0xffff0000u:1000u;
  g_trial_active=true;g_trial_start_ms=base;clock_ms=base;
  g_reg_catalog_len=7*kRegFragMax;configureFragments();updateRegisterParent(clock_ms,parent,65535);
  for(uint8_t i=0;i<2;i++){
   registrationTick(clock_ms);assert(g_reg_tx_pending && g_reg_frag_next==i);
   complete(true);clock_ms=g_reg_next_ms;
  }
  assert(g_reg_frag_next==2);
  if(name=="direct_change" || name=="active_boot"){
    if(name=="direct_change") mesh.parent=3; else ++deviceid::peer_boot;
    updateRegisterParent(clock_ms,mesh.parent);assert(!g_reg_frag_next && !g_reg_tx_pending);return 0;
  }
  if(name=="pending") {registrationTick(clock_ms);assert(g_reg_tx_pending);}
  clock_ms=base+121000;mesh.parent=0;updateRegisterParent(clock_ms);
  assert(!g_reg_tx_pending && !g_reg_frag_next && g_reg_recovery);
  if(name=="long_wrap"){updateRegisterParent(clock_ms+60001);assert(!lora.registerParentProgress.bound());}
  const auto config_budget=g_registration_trial_ms,fw_budget=g_firmware_trial_ms;
  const auto credited=g_config_trial_parts,retries=g_config_trial_retry_parts;
  if(name=="peer_boot") ++deviceid::peer_boot;
  if(name=="peer_uid") ++deviceid::peer_uid;
  if(name=="root_boot") ++deviceid::root_boot;
  if(name=="own_boot") ++deviceid::currentStamp().boot;
  if(name=="tag") ++deviceid::currentStamp().catalog[0];
  if(name=="unknown_after") deviceid::available=false;
  if(name=="interleaved_parent" || name=="interleaved_root"){
    const uint8_t id=name=="interleaved_parent"?parent:protocol::kAddrGateway;
    deviceid::Stamp old;assert(deviceid::peer(id,old));
    lora.registerParentProgress.checkIdentity(id,old.uid,old.boot+1);
    lora.registerParentProgress.checkIdentity(id,old.uid,old.boot);
  }
  if(name=="security_reset"){uint8_t key[protocol::kKeyBytes]={};lora.setSecurity(true,key);}
  if(name=="config_expired"){g_trial_start_ms=base+140308-g_registration_trial_ms;}
  if(name=="firmware_expired"){g_fw_trial_active=true;g_fw_trial_start=base+140308-g_firmware_trial_ms;}
  if(name=="fw_restart")lora.registerParentProgress.invalidate();
  clock_ms+=name=="late"?60000:19308;mesh.parent=name=="other"?3:parent;
  const auto limit=std::min(kRegBackoffMaxMs,g_cfg.beacon_timeout_ms);
  if(name=="duplicate" || name=="old" || name=="same" || name=="wrap"){
    assert(lora.registerParentProgress.stale(parent,65535,clock_ms,limit));
    assert(lora.registerParentProgress.stale(parent,65534,clock_ms,limit));
    assert(!lora.registerParentProgress.stale(parent,0,clock_ms,limit));
    uint8_t sender[6],root[6];memset(sender,parent,6);memset(root,255,6);
    assert(lora.registerParentProgress.verified(parent,sender,deviceid::peer_boot,root,deviceid::root_boot));
    assert(!lora.registerParentProgress.verified(parent,sender,deviceid::peer_boot,root,deviceid::root_boot+1));
    root[0]=1;assert(!lora.registerParentProgress.verified(parent,sender,deviceid::peer_boot,root,deviceid::root_boot));
  }
  updateRegisterParent(clock_ms,name=="cached_only"?0:mesh.parent,name=="duplicate"?65535:name=="old"?65534:0);
  const bool same=name=="same" || name=="wrap";
  assert(g_reg_frag_next==(same?2:0) && g_reg_recovery && !g_reg_tx_pending);
  assert(credited==g_config_trial_parts && retries==g_config_trial_retry_parts &&
         config_budget==g_registration_trial_ms && fw_budget==g_firmware_trial_ms);
  if(name=="pending"){
    registrationTick(clock_ms);assert(!g_reg_tx_pending);complete(true);
    assert(!g_reg_frag_next && !g_reg_tx_pending);
  }
  if(same){
    for(uint8_t i=2;i<7;i++){
      registrationTick(clock_ms);assert(g_reg_frag_next==i && g_reg_tx_pending);
      complete(true);clock_ms=g_reg_next_ms;
    }
    for(uint8_t i=0;i<7;i++){
      registrationTick(clock_ms);assert(g_reg_frag_next==i && g_reg_tx_pending);
      complete(true);clock_ms=g_reg_next_ms;
    }
    assert(g_reg_frag_next==0 && g_reg_recovery);
  }
 }else if(mode.rfind("direct_resume_",0)==0){
  const std::string scenario=mode.substr(14);
  const uint8_t root=protocol::kAddrGateway;
  const uint32_t start=10000;
  lora.sf_=scenario=="fast"?7:12;lora.bw_khz_=125;lora.cr_index_=0;
  g_cfg.node_id=1;g_cfg.beacon_timeout_ms=90000;mesh.parent=root;
  g_trial_active=true;g_trial_start_ms=start;memset(deviceid::currentStamp().catalog,0xa5,8);
  g_reg_catalog_len=6*kRegFragMax;configureFragments();
  LoraP2P::RxFrame beacon{};beacon.frame_type=protocol::kFrameBeacon;
  beacon.hop_src=root;beacon.origin_id=root;beacon.payload_length=7;
  memset(beacon.tx_uid,root,6);memset(beacon.identity.uid,root,6);
  beacon.identity.boot=beacon.tx_boot=deviceid::root_boot;
  auto receive=[&](uint32_t at,uint16_t seq,uint32_t age=0){
   clock_ms=at;beacon.received_ms=at-age;beacon.seq=seq;
   lora.direct_register_window_.observe(beacon.identity.boot,seq,beacon.received_ms);
   assert(!dispatchRegisterBeacon(beacon));
  };
  auto transmit=[&](uint8_t fragment,uint32_t begin,uint32_t done){
   clock_ms=begin;registrationTick(clock_ms);assert(g_reg_tx_pending && g_reg_frag_next==fragment);
   clock_ms=done;complete(true);assert(!g_reg_tx_pending);
  };
  for(uint8_t i=0;i<6;++i){
   const uint32_t at=start+30000*i;
   if(scenario!="no_beacon")receive(at,uint16_t(65530+i));else clock_ms=at;
   transmit(i,at+1000,at+9692);
  }
  assert(g_reg_recovery && !g_reg_frag_next);
  const uint32_t last=start+5*30000;
  // Las dos partes salen antes de la escucha reservada. El tercer anuncio puede perderse durante la recepción.
  transmit(0,last+31000,last+39692);
  transmit(1,last+61000,last+69692);
  if(scenario=="pending"){
   // Ni siquiera un CAD ocupado se cancela en el trayecto directo.
   clock_ms=g_reg_next_ms;registrationTick(clock_ms);assert(g_reg_tx_pending);
   const auto& frame=sent.back();
   memcpy(lora.last_tx_,frame.data(),frame.size());lora.last_tx_len_=frame.size();
   lora.tx_in_flight_=true;lora.busy_retry_pending_=true;
  }
  const uint32_t timeout=g_registration_trial_ms,reply=g_config_trial_reply_ms;
  clock_ms=last+90000;mesh.parent=0;updateRegisterParent(clock_ms);
  if(scenario=="boot" || scenario=="boot_bounce"){
   auto& progress=lora.registerParentProgress;
   progress.checkIdentity(root,beacon.tx_uid,++deviceid::root_boot);
   if(scenario=="boot_bounce")progress.checkIdentity(root,beacon.tx_uid,--deviceid::root_boot);
   beacon.identity.boot=beacon.tx_boot=deviceid::root_boot;
  }
  if(scenario=="uid_bounce"){
   ++beacon.tx_uid[0];lora.registerParentProgress.checkIdentity(root,beacon.tx_uid,beacon.tx_boot);
   --beacon.tx_uid[0];lora.registerParentProgress.checkIdentity(root,beacon.tx_uid,beacon.tx_boot);
  }
  if(scenario=="unknown_root"){++beacon.tx_uid[0];++beacon.identity.uid[0];}
  if(scenario=="tag")++deviceid::currentStamp().catalog[0];
  if(scenario=="source")++deviceid::currentStamp().boot;
  if(scenario=="wrong_uid")++beacon.tx_uid[0];
  if(scenario=="wrong_boot")++beacon.tx_boot;
  if(scenario=="wrong_hop")beacon.payload[0]=1;
  if(scenario=="wrong_parent")beacon.payload[1]=1;
  if(scenario=="wrong_target")beacon.hop_dst=7;
  if(scenario=="directed")beacon.hop_dst=g_cfg.node_id;
  const uint32_t readopt=clock_ms+(scenario=="expired"?60000u:29596u);
  if(scenario=="cached"){clock_ms=readopt;mesh.parent=root;updateRegisterParent(clock_ms);}
  else {
   if(scenario=="duplicate"){
    receive(readopt,65535);assert(!mesh.hasParent());receive(readopt+10,65534);assert(!mesh.hasParent());
   }
   receive(readopt+20,0,scenario=="old_rx"?1000:0);
  }
  const bool resumes=scenario=="same" || scenario=="duplicate" || scenario=="directed";
  assert(g_reg_frag_next==(resumes?2:0) && !g_reg_tx_pending);
  assert(g_registration_trial_ms==timeout && g_config_trial_reply_ms==reply);
  if(scenario=="pending")assert(lora.busy_retry_pending_ && lora.register_tx_fragment_==2);
  if(resumes){
   transmit(2,clock_ms+1000,clock_ms+9692);
   assert(g_reg_frag_next==3 && !lora.relayRegisterWindow.tracking(root,clock_ms));
  }
 }else if(mode=="physical_cad_loss"){
  const uint8_t parent=1;mesh.parent=parent;lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  g_trial_active=true;g_trial_start_ms=18000;g_cfg.beacon_timeout_ms=90000;
  memset(deviceid::currentStamp().catalog,0xa5,8);
  g_reg_catalog_len=7*kRegFragMax;configureFragments();
  auto beacon=[&](uint32_t at,uint16_t seq){
   clock_ms=at;deviceid::Stamp relay,root;
   assert(deviceid::peer(parent,relay) && deviceid::peer(255,root));
   assert(lora.registerParentProgress.verified(parent,relay.uid,relay.boot,root.uid,root.boot));
   updateRegisterParent(at,parent,seq);
   assert(lora.relayRegisterWindow.observe(parent,root.boot,seq,at));
  };
  auto submit=[&](uint32_t at,uint8_t next){
   clock_ms=at;registrationTick(at);assert(g_reg_tx_pending && g_reg_frag_next==next);
  };
  beacon(157100,10);submit(157400,0);clock_ms=166400;complete(true);
  beacon(197700,11);submit(198000,1);clock_ms=207000;complete(true);
  assert(g_registration_trial_ms==360000 && g_config_trial_parts==2);
  submit(281700,2);
  // El doble de transporte conserva el mismo paquete admitido por sendNodeRegister.
  const auto& frame=sent.back();memcpy(lora.last_tx_,frame.data(),frame.size());lora.last_tx_len_=frame.size();
  lora.tx_in_flight_=true;lora.busy_retry_pending_=true;lora.busy_at_ms_=290392;
  clock_ms=288100;mesh.parent=0;updateRegisterParent(clock_ms);
  assert(!g_reg_tx_pending && !lora.busy_retry_pending_ && lora.register_tx_fragment_==UINT8_MAX);
  assert(lora.registerParentProgress.bound() && g_config_trial_parts==2 && g_registration_trial_ms==360000);
  mesh.parent=parent;beacon(307100,19);
  assert(g_reg_frag_next==2 && !g_config_trial_retry_parts && g_registration_trial_ms==360000);
  submit(307500,2);clock_ms=316400;complete(true);
  assert(g_reg_frag_next==3 && g_config_trial_parts==3 && g_registration_trial_ms==420000);
 }else if(mode=="limits"){'''


class RegisterParentProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = native.IDENTITY_CPP
        original = 'bool peer(uint8_t id,Stamp& stamp){if(!id)return false;memset(stamp.uid,id,6);stamp.boot=1;return true;}'
        replacement = '''
uint32_t peer_boot=7,root_boot=5; uint8_t peer_uid=2; bool available=true;
bool peer(uint8_t id,Stamp& stamp){
 if(!id || (id==2 && !available))return false;
 memset(stamp.uid,id==2?peer_uid:id,6);stamp.boot=id==2?peer_boot:id==255?root_boot:1;
 return true;
}'''
        driver=(native.SRC/'lora.cpp').read_text()
        security=function(driver,'void LoraP2P::setSecurity(bool enabled, const uint8_t key[protocol::kKeyBytes])')
        main=(native.SRC/'main.cpp').read_text()
        dispatch=main[main.index('            case protocol::kFrameBeacon: {',main.index('void processLoraRx()')):
                      main.index('            case protocol::kFrameSnRequest:',main.index('void processLoraRx()'))]
        handler="""
struct TestInvitation { uint8_t parent;uint16_t seq;uint32_t boot,at; };
extern const uint32_t kRegBackoffMaxMs;
void updateRegisterParent(uint32_t,uint8_t,uint16_t);
void handleBeacon(const LoraP2P::RxFrame& frame){mesh.parent=frame.hop_src;}
bool dispatchRegisterBeacon(const LoraP2P::RxFrame& f){
 TestInvitation invitation{};switch(f.frame_type){
""" + dispatch + """}return invitation.parent!=0;}
"""
        ccm=native.CCM+'''
constexpr int MBEDTLS_CIPHER_ID_AES=1;
inline void mbedtls_ccm_free(mbedtls_ccm_context*){}
inline void mbedtls_ccm_init(mbedtls_ccm_context*){}
inline int mbedtls_ccm_setkey(mbedtls_ccm_context*,int,const uint8_t*,unsigned){return 0;}
'''
        with patch.object(native,'IDENTITY_CPP',fixture.replace(original,replacement)), \
             patch.object(native,'CCM',ccm), patch.object(native,'HARNESS',native.HARNESS+security+handler), \
             patch.object(native,'CASES',native.CASES.replace(' }else if(mode=="limits"){',CASES)):
            native.RegisterFragmentationTests.setUpClass.__func__(cls)

    def test_same_relay_returns_after_cad_busy_on_the_third_part(self):
        native.RegisterFragmentationTests.run_native(self,'motion-controls.json',True,'physical_cad_loss')

    def test_direct_root_returns_during_second_round(self):
        for scenario in ('same','duplicate','directed','cached','expired','boot','boot_bounce','source','tag',
                         'uid_bounce','unknown_root','wrong_uid','wrong_boot','wrong_hop','wrong_parent','wrong_target',
                         'old_rx','no_beacon','clear','fast','pending'):
            with self.subTest(scenario=scenario):
                native.RegisterFragmentationTests.run_native(
                    self,'sensor-controls.json',scenario!='clear','direct_resume_'+scenario)

    def test_resume_and_fallback(self):
        for kind in ('same','wrap','duplicate','old','pending','late','long_wrap','other','direct_change','active_boot','peer_boot',
                     'peer_uid','root_boot','own_boot','tag','unknown','unknown_after','clear','fast',
                     'interleaved_parent','interleaved_root','cached_only','security_reset','fw_restart','config_expired','firmware_expired'):
            with self.subTest(kind=kind):
                native.RegisterFragmentationTests.run_native(self,'sensor-controls.json',kind!='clear','resume_'+kind)
