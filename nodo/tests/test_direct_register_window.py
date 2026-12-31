"""Comprueba el comienzo de cada parte respecto al beacon que acaba de oír el Atom."""
import unittest
from unittest.mock import patch
import test_register_fragmentation as register
import test_tx_ack_timing as timing

CATALOG_CASE=r'''
 }else if(mode=="direct_window"){
  using namespace protocol;
  mesh.parent=255;lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  g_reg_catalog_len=6*182;configureFragments();
  auto& turn=lora.direct_register_window_;
  const auto base=uint32_t(0xfffff000);
  clock_ms=base;turn.observe(3,65535,clock_ms);
  clock_ms=base+1800;registrationTick(clock_ms);assert(sent.empty());
  clock_ms=base+30000;turn.observe(3,0,clock_ms);
  clock_ms+=1000;
  for(unsigned slot=1;slot<=3;slot++){
   for(unsigned i=0;i<2;i++){
    const auto index=g_reg_frag_next;registrationTick(clock_ms);
    assert(g_reg_tx_pending && index==2*(slot-1)+i);
    clock_ms+=8692;complete(true);clock_ms+=1000;
   }
   const auto before=sent.size();registrationTick(clock_ms);
   assert(!g_reg_tx_pending && sent.size()==before);
   clock_ms=base+(slot+1)*30000;turn.observe(3,slot,clock_ms);clock_ms+=1000;
  }
  assert(sent.size()==6 && !g_registered);
 }else if(mode=="third_root_beacon"){
  const uint32_t base=0xffff8000u, period=30030, air=8692, beacon=2794;
  DirectRegisterWindow initial;initial.observe(190,9,base);
  assert(initial.permits(base+82000,air,beacon));
  mesh.parent=255;lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  auto& w=lora.direct_register_window_;w.observe(190,8,base-period);w.observe(190,9,base);
  const uint32_t last_start=3*period-air-beacon-800;
  assert(w.permits(base+2*period,air,beacon));
  assert(w.permits(base+last_start,air,beacon) && !w.permits(base+last_start+1,air,beacon));
  assert(!w.permits(base+3*period+799,air,beacon) && w.permits(base+3*period+800,air,beacon));
  assert(w.permits(base+82000,air,beacon,true));
  assert(w.permits(base+4*period-5000,air,beacon));
  DirectRegisterWindow short_period;short_period.observe(1,1,base-13500);short_period.observe(1,2,base);
  assert(short_period.permits(base+39000,air,beacon));
  g_reg_catalog_len=kRegFragMax*2;configureFragments();
  clock_ms=base+82000;registrationTick(clock_ms);assert(!g_reg_tx_pending && sent.empty());
  g_reg_recovery=true;clock_ms+=1100;registrationTick(clock_ms);assert(!g_reg_tx_pending && sent.empty());
  clock_ms=base+3*period+850;registrationTick(clock_ms);assert(g_reg_tx_pending && sent.size()==1);
  clock_ms+=air;complete(true);
 }else if(mode=="scope_and_guards"){
  using namespace protocol;
  mesh.parent=255;lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  auto& turn=lora.direct_register_window_;turn.observe(4,5,1000);turn.observe(4,6,31000);
  uint8_t data[182]={};auto submit=[&](uint8_t parent,uint8_t length){
   return lora.sendNodeRegister(parent,0,1,data,length);
  };
  clock_ms=53500;assert(submit(255,182)==LoraP2P::Status::TX_FAILED && sent.empty());
  assert(submit(255,10)==LoraP2P::Status::OK);complete(true);
  clock_ms=55000;assert(submit(2,182)==LoraP2P::Status::OK);complete(true);
  lora.sf_=7;assert(submit(255,182)==LoraP2P::Status::OK);complete(true);
  lora.sf_=12;clock_ms=61000;turn.observe(4,7,clock_ms);lora.holdQueue(4000);
  assert(submit(255,182)==LoraP2P::Status::TX_FAILED);
  clock_ms+=4000;lora.firmware_only_=true;assert(submit(255,182)==LoraP2P::Status::OK);complete(true);
  lora.tx_in_flight_=true;assert(submit(255,182)==LoraP2P::Status::TX_FAILED);
  lora.tx_in_flight_=false;lora.txq_count_=1;assert(submit(255,182)==LoraP2P::Status::TX_FAILED);
 }else if(mode=="missed_and_slow_beacons"){
  DirectRegisterWindow w;assert(w.permits(5,8692,2794));
  w.observe(8,3,100);w.observe(8,4,60100);
  assert(w.permits(91000,8692,2794) && !w.permits(112000,8692,2794));
  assert(!w.permits(120250,8692,2794) && w.permits(122000,8692,2794));
  assert(w.permits(190000,8692,2794));
  w.observe(8,4,190000);w.observe(7,40,190000);assert(w.permits(190000,8692,2794));
  w.observe(9,1,200000);assert(!w.permits(201700,8692,2794));
 }else if(mode.rfind("contention_",0)==0){
  using Status=LoraP2P::Status;
  const std::string scenario=mode.substr(11);
  const uint32_t base=0xffffff00u, period=30000, air=8692;
  lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;
  auto& window=lora.direct_register_window_;
  if(scenario!="initial")window.observe(4,65534,base-(scenario=="narrow"?14000:period));
  window.observe(4,65535,base);
  uint8_t data[kRegFragMax]={};
  auto submit=[&](uint8_t index=0,uint8_t parent=protocol::kAddrGateway){
   return lora.sendNodeRegister(parent,index,3,data,sizeof(data));
  };
  clock_ms=base;
  if(scenario!="scheduler" && scenario!="recovery" && scenario!="alternate")lora.setRegisterTxCallback(nullptr);
  if(scenario=="solo" || scenario=="expired"){
   if(scenario=="expired"){
    window.noteContender(clock_ms);
    window.observe(4,0,base+period);
    window.observe(4,1,base+2*period);
    clock_ms=base+2*period+1;
   }
   test_entropy=1251;
   assert(submit()==Status::REGISTER_BACKOFF);
   clock_ms+=624;
   assert(!lora.directRegisterBackoffDue(clock_ms));
   ++clock_ms;
   assert(lora.directRegisterBackoffDue(clock_ms) && submit()==Status::OK && sent.size()==1);
   return 0;
  }
  if(scenario=="initial" || scenario=="narrow"){
   clock_ms+=scenario=="initial"?1000:1400;
   test_entropy=1601;
   assert(submit()==Status::REGISTER_BACKOFF);
   const uint32_t admitted_at=clock_ms;
   while(clock_ms-admitted_at<=800 && !lora.directRegisterBackoffDue(clock_ms))++clock_ms;
   assert(clock_ms!=admitted_at && clock_ms-admitted_at<=800);
   assert(window.permits(clock_ms,air,2794) && submit()==Status::OK && sent.size()==1);
   return 0;
  }
  if(scenario=="scope"){
   test_entropy=1601;
   lora.sf_=7;
   assert(submit()==Status::OK && sent.size()==1);
   complete(true);lora.sf_=11;
   assert(submit(1)==Status::OK && sent.size()==2);
   complete(true);lora.sf_=12;
   assert(submit(2,2)==Status::OK && sent.size()==3);
   assert(!lora.directRegisterBackoffDue(clock_ms));
   return 0;
  }
  if(scenario=="scheduler"){
   g_reg_catalog_len=3*kRegFragMax;configureFragments();
   g_reg_parent=protocol::kAddrGateway;g_reg_next_ms=clock_ms;
   test_entropy=550;
   registrationTick(clock_ms);
   assert(!g_reg_tx_pending && sent.empty());
   clock_ms+=274;
   assert(!lora.directRegisterBackoffDue(clock_ms));
   ++clock_ms;
   assert(lora.directRegisterBackoffDue(clock_ms));
   runDirectRegisterScheduler();
   assert(g_reg_tx_pending && sent.size()==1 && !lora.directRegisterBackoffDue(clock_ms));
   return 0;
  }
  if(scenario=="recovery" || scenario=="alternate"){
   const uint32_t cadence=scenario=="alternate"?22000:period;
   window.observe(5,3,base-cadence);
   window.observe(5,5,base);
   g_reg_catalog_len=6*kRegFragMax;configureFragments();
   g_cfg.relay_enabled=true;g_reg_recovery=true;g_reg_parent=protocol::kAddrGateway;
   g_reg_next_ms=base+1000;
   test_entropy=151;
   runDirectRegisterScheduler();
   assert(sent.empty() && !lora.directRegisterBackoffDue(base+75));
   g_reg_next_ms=base;g_cfg.relay_enabled=false;
   runDirectRegisterScheduler();
   assert(sent.empty() && !lora.directRegisterBackoffDue(base+75));
   g_cfg.relay_enabled=true;lora.tx_in_flight_=true;
   runDirectRegisterScheduler();
   assert(sent.empty() && !lora.directRegisterBackoffDue(base+75));
   lora.tx_in_flight_=false;
   for(uint8_t n=0;n<4;++n){
    clock_ms=base+n*cadence;
    if(n)window.observe(5,5+2*n,clock_ms);
    const size_t before=sent.size();
    runDirectRegisterScheduler();
    clock_ms+=74;runDirectRegisterScheduler();assert(sent.size()==before);
    ++clock_ms;runDirectRegisterScheduler();
    const bool enabled=scenario=="recovery" || (n%2)==1;
    assert(sent.size()==before+size_t(enabled));
    if(enabled){
     assert(g_reg_tx_pending && !lora.directRegisterBackoffDue(clock_ms));
     clock_ms+=air;
     complete(true);assert(!g_reg_tx_pending);
    }
   }
   return 0;
  }
  if(scenario=="short"){
   test_entropy=1600;
   assert(submit()==Status::REGISTER_BACKOFF);
   test_entropy=0;
   clock_ms=base+300;window.observe(4,65535,clock_ms);
   assert(submit()==Status::REGISTER_BACKOFF && sent.empty());
   clock_ms=base+799;
   assert(!lora.directRegisterBackoffDue(clock_ms));
   clock_ms=base+800;
   assert(lora.directRegisterBackoffDue(clock_ms) && submit()==Status::OK && sent.size()==1);
   complete(true);
   clock_ms=base+air+1000;test_entropy=600;
   assert(submit(1)==Status::REGISTER_BACKOFF);
   clock_ms+=299;assert(!lora.directRegisterBackoffDue(clock_ms));
   ++clock_ms;assert(lora.directRegisterBackoffDue(clock_ms) && submit(1)==Status::OK && sent.size()==2);
   return 0;
  }
  if(scenario=="guards"){
   test_entropy=800;
   assert(submit()==Status::REGISTER_BACKOFF);
   clock_ms+=100;lora.holdQueue(1300);
   clock_ms+=300;
   assert(submit()!=Status::OK && sent.empty());
   clock_ms+=1000;lora.tx_in_flight_=true;
   assert(submit()!=Status::OK && sent.empty());
   lora.tx_in_flight_=false;lora.txq_count_=1;
   assert(submit()!=Status::OK && sent.empty());
   lora.txq_count_=0;test_entropy=0;
   assert(submit()==Status::REGISTER_BACKOFF);
   clock_ms+=399;assert(!lora.directRegisterBackoffDue(clock_ms));
   ++clock_ms;assert(lora.directRegisterBackoffDue(clock_ms) && submit()==Status::OK && sent.size()==1);
   return 0;
  }
  assert(scenario=="late" || scenario=="beacon");
  window.noteContender(clock_ms);
  test_entropy=1;
  assert(submit()==Status::REGISTER_BACKOFF);
  const bool cross=scenario=="beacon";
  test_entropy=0;
  if(cross){
   clock_ms=base+period;window.observe(4,0,clock_ms);
   assert(!lora.directRegisterBackoffDue(clock_ms));
   assert(submit()==Status::REGISTER_BACKOFF);
  }else{
   clock_ms=base+400;window.observe(4,65535,clock_ms);
  }
  const uint32_t start=cross?base+period:base;
  for(uint32_t elapsed=500;elapsed<18000;elapsed+=50){
   clock_ms=start+elapsed;
   if(!lora.directRegisterBackoffDue(clock_ms))continue;
   const Status result=submit();
   if(result==Status::OK){
    assert(elapsed>=air && sent.size()==1);
    assert(window.permits(clock_ms,air,2794));
    return 0;
   }
   assert(result==Status::REGISTER_BACKOFF && sent.empty());
  }
  assert(false);
 }else if(mode.rfind("trial_direct_",0)==0){
  const auto test=mode.substr(13);
  const uint32_t start=0xffff0000u, period=test=="cap"?120000:30000;
  g_trial_start_ms=start;g_trial_active=test!="firmware";g_fw_trial_active=true;
  lora.sf_=test=="fast"?7:12;lora.bw_khz_=125;lora.cr_index_=0;
  memset(deviceid::currentStamp().catalog,0xa5,8);
  g_reg_catalog_len=6*kRegFragMax;configureFragments();assert(g_reg_frag_total==6);
  auto& win=lora.direct_register_window_;
  if(test!="missing" && test!="initial")win.observe(1,1,start-period);
  if(test!="missing")win.observe(1,2,start);
  auto beginPart=[&](uint8_t index,uint32_t age){
   clock_ms=start+age;registrationTick(clock_ms);
   assert(g_reg_tx_pending && index==g_reg_frag_next);
  };
  auto endPart=[&](bool ok,uint32_t age){clock_ms=start+age;complete(ok);};
  auto sendPart=[&](uint8_t index,uint32_t age){
   beginPart(index,age);endPart(true,age+8692);
  };
  beginPart(0,1000);
  if(test=="source")++deviceid::currentStamp().boot;
  if(test=="sticky"){
   uint8_t uid[6];memset(uid,255,6);
   lora.registerParentProgress.checkIdentity(255,uid,2);
   lora.registerParentProgress.checkIdentity(255,uid,1);
  }
  endPart(true,9692);
  if(test=="route"){
   beginPart(1,period+1000);mesh.parent=2;updateRegisterParent(clock_ms);
   endPart(true,period+9692);assert(!g_reg_tx_pending && !g_reg_frag_next);
   mesh.parent=255;updateRegisterParent(clock_ms);
   assert(!lora.directTrialPeriodMs() && !g_config_direct_retry_granted);
   sendPart(0,2*period+1000);
  }
  const uint32_t second=test=="route"?3*period+1000:period+1000;
  for(uint8_t i=1;i<5;++i)sendPart(i,second+uint32_t(i-1)*30000);
  if(test=="root")win.observe(2,1,start+second+4*30000);
  const uint32_t fifth_budget=g_registration_trial_ms;
  const uint32_t last_launch=test=="cap"?255000:second+4*30000;
  beginPart(5,last_launch);
  if(test=="retry"){
   endPart(false,last_launch+1000);assert(!g_config_direct_retry_granted);
   beginPart(5,last_launch+10000);
  }
  const uint32_t deadline_before=fifth_budget;
  endPart(true,test=="late"?deadline_before:test=="near"?deadline_before-1:last_launch+20000);
  const bool earn=test!="source" && test!="root" && test!="sticky" && test!="late" &&
                  test!="firmware" && test!="fast" && test!="missing";
  assert(g_config_direct_retry_granted==earn);
  const uint32_t air=lora.frameAirtimeMs(protocol::kOverhead+protocol::kMaxPayload);
  if(test=="fast"){assert(g_registration_trial_ms==240000 && g_firmware_trial_ms==240000);return 0;}
  const uint32_t full=240000+2*6*air;
  assert(g_firmware_trial_ms==full);
  if(test=="late"){
   assert(g_registration_trial_ms==deadline_before && !g_config_trial_reply_ms);
   trialTick(start+deadline_before);assert(ESP.restarts==1);return 0;
  }
  if(!earn){assert(g_registration_trial_ms==(test=="firmware"?240000:full));return 0;}
  const auto reply=500+lora.frameAirtimeMs(5+(lora.securityEnabled()?protocol::kSecOverhead:protocol::kOverhead));
  const auto budget=full+std::min(uint32_t(240000-reply),6*period);
  assert(g_registration_trial_ms==budget);
  win.observe(1,9,clock_ms+100000);
  win.observe(1,10,start+budget-13000);
  beginPart(0,budget-12000);endPart(true,budget-1);
  assert(g_registration_trial_ms==budget && g_config_trial_reply_ms==budget-1+reply);
  assert(g_config_trial_reply_ms<=full+240000);
  const uint32_t guarded=g_config_trial_reply_ms;
  win.observe(1,11,start+budget+reply+10000);
  beginPart(1,budget+reply+11000);endPart(true,budget+reply+20000);
  assert(g_registration_trial_ms==budget && g_config_trial_reply_ms==guarded);
  trialTick(start+guarded-1);assert(g_trial_active && !ESP.restarts);
  trialTick(start+guarded);assert(!g_trial_active && ESP.restarts==1);
 }else if(mode=="limits"){'''

class DirectTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness = register.HARNESS.replace(
            'uint32_t esp_random(){return 0;}',
            'uint32_t test_entropy=0; uint32_t esp_random(){return test_entropy;}')
        loop = timing.function((timing.SRC / 'main.cpp').read_text(), 'void loop()')
        start = loop.index('        const uint32_t register_now = millis();')
        stop = loop.index('        // Emisión diferida', start)
        scheduler = 'void runDirectRegisterScheduler(){\n' + loop[start:stop] + '}\n'
        cases = scheduler + register.CASES.replace(' }else if(mode=="limits"){', CATALOG_CASE)
        with patch.object(register, 'HARNESS', harness), patch.object(register, 'CASES', cases):
            register.RegisterFragmentationTests.setUpClass.__func__(cls)

    def test_direct_physical_turn_and_guards(self):
        for mode in ('direct_window','scope_and_guards','missed_and_slow_beacons','third_root_beacon'):
            with self.subTest(mode=mode):
                register.RegisterFragmentationTests.run_native(self,'sensor-controls.json',True,mode)

    def test_direct_register_contention(self):
        for case in ('short', 'late', 'beacon', 'guards', 'scope', 'scheduler', 'initial', 'narrow',
                     'solo', 'expired', 'recovery', 'alternate'):
            with self.subTest(case=case):
                register.RegisterFragmentationTests.run_native(
                    self, 'sensor-controls.json', True, 'contention_' + case)

    def test_direct_config_trial_requires_one_complete_round_in_the_same_session(self):
        for case in ('normal','near','late','initial','missing','cap','retry','source','root',
                     'sticky','route','firmware','fast'):
            with self.subTest(case=case):
                register.RegisterFragmentationTests.run_native(
                    self,'sensor-controls.json',True,'trial_direct_'+case)
        register.RegisterFragmentationTests.run_native(self,'sensor-controls.json',False,'trial_direct_normal')

class DirectBusyTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver=(timing.SRC/'lora.cpp').read_text()
        airtime=timing.function(driver,'uint32_t LoraP2P::airtimeMs(size_t len_bytes) const')
        stub='uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}'
        harness=timing.HARNESS.replace(stub,'constexpr uint16_t kPreambleSymbols=8;\n'+airtime)
        cases=timing.CASES[:timing.CASES.index(' if(name=="firmware_only_queue"')]+r'''
 lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;lora.sec_enabled_=true;
 if(name.rfind("third_cad_",0)==0){
  const auto kind=name.substr(10);const uint32_t base=213312, period=30030;
  auto& turn=lora.direct_register_window_;turn.observe(190,8,base-period);turn.observe(190,9,base);
  if(kind=="fast")lora.sf_=7;
  auto part=frame(0,255,kind=="forwarded"?2:1,
     kind=="raw"?protocol::kFrameModbusRawReady:protocol::kFrameNodeRegister);
  part.resize(242);part[protocol::kOffHopSrc]=1;
  if(kind=="relay")part[protocol::kOffHopDst]=2;
  clock_ms=284400;lora.sendRaw(part.data(),part.size());
  uart.feed("AT_BUSY_ERROR");lora.poll();
  assert(lora.busy_retry_pending_ && !lora.txTimeouts() && uart.writes.size()==1);
  advance(294800);
  if(kind=="missing" || kind=="returned"){
   assert(lora.busy_retry_pending_ && !lora.busy_tries_ && uart.writes.size()==1);
   advance(303340);assert(uart.writes.size()==1);
   if(kind=="returned"){
    turn.observe(190,17,303340);advance(303600);
   }else{
    advance(base+3*period+799);assert(uart.writes.size()==1);
    advance(base+3*period+1050);
   }
  }
  assert(!lora.busy_retry_pending_ && lora.busy_tries_==1 && uart.writes.size()==2 && !lora.txTimeouts());return 0;
 }
 auto& w=lora.direct_register_window_;w.observe(1,1,100);w.observe(1,2,30100);
 auto f=frame(1,255,1,protocol::kFrameNodeRegister);
 f.resize(242);f[protocol::kOffHopSrc]=1;f[protocol::kOffHopDst]=255;
 clock_ms=42100;lora.sendRaw(f.data(),f.size());uart.feed("AT_BUSY_ERROR");lora.poll();
 advance(lora.busy_at_ms_);assert(uart.writes.size()==1 && lora.busy_retry_pending_ && !lora.busy_tries_ && !lora.txTimeouts());
 w.observe(1,3,60100);advance(60200);
 assert(uart.writes.size()==2 && lora.busy_tries_==1 && !lora.txTimeouts());
}
'''
        with patch.object(timing,'HARNESS',harness),patch.object(timing,'CASES',cases):
            timing.TxAckTimingTests.setUpClass.__func__(cls)

    def test_busy_retry_checks_real_write(self):
        for name in ('direct_busy','third_cad_missing','third_cad_returned','third_cad_relay',
                     'third_cad_forwarded','third_cad_raw','third_cad_fast'):
            with self.subTest(name=name):
                timing.TxAckTimingTests.check_case(self,name)

if __name__=='__main__':unittest.main()
