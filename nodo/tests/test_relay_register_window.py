"""Comprueba que los reintentos de CAD ocupan un turno vigente del padre del nodo."""
import unittest
from unittest.mock import patch
import test_tx_ack_timing as timing


class RelayBusyTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver=(timing.SRC/'lora.cpp').read_text()
        airtime=timing.function(driver,'uint32_t LoraP2P::airtimeMs(size_t len_bytes) const')
        harness=timing.HARNESS.replace('uint32_t LoraP2P::airtimeMs(size_t) const{return 100;}',
            'constexpr uint16_t kPreambleSymbols=8;\n'+airtime)
        cases=timing.CASES[:timing.CASES.index(' if(name=="firmware_only_queue"')]+r'''
 lora.sf_=12;lora.bw_khz_=125;lora.cr_index_=0;auto& w=lora.relayRegisterWindow;
 uint32_t base=0xfffff000;clock_ms=base;w.reset(3);
 assert(w.observe(3,5,65535,base) && w.permits(3,base));
 auto f=frame(2,255,1,protocol::kFrameNodeRegister);f[protocol::kOffHopSrc]=1;f[protocol::kOffHopDst]=3;
 lora.sendRaw(f.data(),f.size());w.close();uart.feed("AT_BUSY_ERROR");lora.poll();
 advance(lora.busy_at_ms_);assert(uart.writes.size()==1 && lora.busy_retry_pending_ && !lora.busy_tries_ && !lora.txTimeouts());
 if(name=="stale_parent"){
    w.reset(4);advance(clock_ms+250);assert(uart.writes.size()==1 && !lora.tx_in_flight_);
 }else{
    assert(!w.observe(3,4,9,base+20000));
    assert(!w.observe(3,5,65535,base+21000));
    assert(!w.permits(3,base+20000));
    assert(w.observe(3,5,0,base+30000));advance(base+30200);
    assert(uart.writes.size()==2 && !lora.busy_retry_pending_ && lora.busy_tries_==1 && !lora.txTimeouts());
    assert(!w.permits(3,base+30200));assert(w.permits(3,base+93000));
 }
}
'''
        with patch.object(timing,'HARNESS',harness),patch.object(timing,'CASES',cases):
            timing.TxAckTimingTests.setUpClass.__func__(cls)

    def test_authentic_parent_cad_turn_and_loss(self):
        for mode in ('next_turn','stale_parent'):
            with self.subTest(mode=mode):timing.TxAckTimingTests.check_case(self,mode)
