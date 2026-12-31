"""Reensambla el contrato MQTT real del Gateway con el código C++ del nodo."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_mqtt_status import ARDUINO

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'gateway/pi-service'))
from mqtt_identity_service import identity_packets

HARNESS=r'''
#include "mqtt_identity_transport.h"
#include "mqtt_identity.h"
#include <iostream>
#include <string>
uint32_t now_ms=100;
std::string active_fingerprint(64, 'b');
bool automatic_due=false;
bool Nbiot::mqttSubscribe(const char*) { return true; }
bool Nbiot::mqttPublish(const char* topic,const char* payload,uint8_t) {
    std::cout<<"PUBLISH:"<<topic<<":"<<payload<<"\n";
    return true;
}
namespace mqttcredentials {
std::string serverRootFingerprint(const std::string& ca,uint64_t) {
    return ca == "new-ca" ? std::string(64,'d') : std::string{};
}
}
namespace mqttidentity {
PublicTrust material;
PublicTrust publicTrust() { return material; }
bool publicTrustInProgress(uint32_t now) {
    return material.state != TrustState::NONE && material.state != TrustState::ACTIVATED && material.expires_at > now;
}
bool readPublicTrust(JsonObjectConst value,PublicTrust& plan) {
    plan.request_id = value["request_id"] | "";
    plan.device_uid = value["device_uid"] | "";
    plan.deployment = value["deployment_id"] | "";
    plan.candidate_fingerprint = value["candidate_fingerprint"] | "";
    plan.next_root_fingerprint = value["next_root_fingerprint"] | "";
    plan.probe_port = value["probe_port"] | 0;
    plan.expires_at = value["expires_at"] | 0U;
    plan.old_ca = value["old_ca"] | "";
    plan.next_ca = value["next_ca"] | "";
    return plan.request_id.size() == 32;
}
bool stagePublicTrust(const PublicTrust& plan,const std::string& old,uint32_t) {
    if (old != "old-ca" || plan.old_ca != old || plan.next_ca != "new-ca") return false;
    material = plan;
    material.state = TrustState::STAGED;
    std::cout<<"TRUST:staged\n";
    return true;
}
std::string requestId() { return "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"; }
bool stage(const char* text,size_t length,bool,const std::string& identifier,const std::string& expected) {
    if (!identifier.empty() && expected != active_fingerprint) return false;
    std::cout<<"STAGED:"<<std::string(text,length)<<"\n";
    return true;
}
bool renewalDue(uint32_t) { return automatic_due; }
bool renewalStatus(const std::string& uid,std::string& fingerprint,bool& can_renew) {
    if (!uid.empty() && uid != "aabbccddeeff") return false;
    fingerprint = active_fingerprint;
    can_renew = true;
    return true;
}
bool request(std::string& csr) {
    csr = "-----BEGIN CERTIFICATE REQUEST-----\nYQ==\n-----END CERTIFICATE REQUEST-----";
    return true;
}
}
int main() {
 Nbiot modem;MqttIdentityTransport transport;
 if(!transport.connected(modem,"112233445566",7,"old-ca"))return 2;
 std::string line;
 while(std::getline(std::cin,line)) {
    if (line == "TICK") {
        now_ms += 31000;
        transport.tick(modem,1800000000);
    } else if (line == "DUE") {
        automatic_due = true;
    } else if (line == "PREPARED") {
        mqttidentity::material.state = mqttidentity::TrustState::PREPARED;
        mqttidentity::material.client_fingerprint = active_fingerprint;
        transport.connected(modem,"112233445566",7,"old-ca");
    } else if (line.rfind("ACTIVE:",0) == 0) {
        active_fingerprint = line.substr(7);
        transport.connected(modem,"112233445566",7);
    } else if (line.rfind("CMD:",0) == 0) {
        const bool accepted = transport.receive("modulinkr/v2/112233445566/7/cmd",line.c_str()+4);
        std::cout<<"COMMAND:"<<accepted<<"\n";
    } else {
        transport.receive("modulinkr/v2/112233445566/7/identity/response/0",line.c_str());
    }
 }
 const bool reconnect = transport.tick(modem,1800000000);
 std::cout<<"RECONNECT:"<<reconnect<<"\n";
}
'''


@unittest.skipUnless(os.environ.get('MODULINKR_TEST_MBEDTLS'),'mbedTLS nativo de pruebas no configurado')
class TransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory=tempfile.TemporaryDirectory(prefix='modulinkr-mqtt-transport-');cls.addClassCleanup(cls.directory.cleanup)
        root=Path(cls.directory.name);(root/'Arduino.h').write_text(ARDUINO)
        (root/'esp_system.h').write_text('#include <cstring>\ninline void esp_fill_random(void* p,size_t n) { memset(p,1,n); }\n')
        (root/'harness.cpp').write_text(HARNESS);cls.binary=root/'transport';dependency=Path(os.environ['MODULINKR_TEST_MBEDTLS'])
        subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-Werror','-O2','-I',str(root),'-I',str(ROOT/'nodo/src'),
            '-I',str(ROOT/'nodo/.pio/libdeps/atom-lite/ArduinoJson/src'),'-I',str(dependency/'include'),
            str(root/'harness.cpp'),str(ROOT/'nodo/src/mqtt_identity_transport.cpp'),'-L',str(dependency/'library'),'-lmbedcrypto','-o',str(cls.binary)],check=True,capture_output=True)

    def run_packets(self,packets):
        return subprocess.run([str(self.binary)],input='\n'.join(packets)+'\n',text=True,capture_output=True,check=True).stdout.splitlines()

    def test_out_of_order_duplicates_and_full_size_response(self):
        result={'request_id':'a'*32,'certificate':'public-certificate-'*1100}
        packets=[payload for _,payload in identity_packets(result)]
        self.assertTrue(all(len(p.encode())<=1024 for p in packets));self.assertGreater(len(packets),30)
        lines=self.run_packets([packets[-1],packets[-1],*packets[-2::-1]])
        self.assertEqual(json.loads(lines[0][7:]),result);self.assertEqual(lines[1],'RECONNECT:1')

    def test_foreign_nonce_invalid_digest_and_missing_fragments_do_not_activate(self):
        result={'request_id':'a'*32,'certificate':'public'*500}
        packets=[payload for _,payload in identity_packets(result)]
        foreign=[json.dumps({**json.loads(p),'request_id':'b'*32}) for p in packets]
        invalid=[json.dumps({**json.loads(p),'sha256':'0'*64}) for p in packets]
        for stream in (foreign,invalid,packets[:-1]):
            self.assertEqual(self.run_packets(stream),['RECONNECT:0'])

    def test_manual_renewal_uses_command_without_due_date_and_confirms_after_connection(self):
        command = {'kind': 'certificate_renewal', 'request_id': 'c'*32,
                   'device_uid': 'aabbccddeeff', 'expected_fingerprint': 'b'*64}
        original = 'CMD:' + json.dumps(command)
        result = {'request_id': 'c'*32, 'certificate': 'public'*500}
        packets = [payload for _, payload in identity_packets(result)]
        prefix = 'PUBLISH:modulinkr/v2/112233445566/7/identity/request:'
        lines = self.run_packets(['CMD:{"kind":"modbus_raw"}', original, 'TICK', *packets])
        self.assertEqual(lines[:2], ['COMMAND:0', 'COMMAND:1'])
        self.assertEqual(json.loads(lines[2].removeprefix(prefix)), {
            'request_id': 'c'*32, 'expected_fingerprint': 'b'*64, 'csr_der': 'YQ=='})
        self.assertEqual(json.loads(lines[3].removeprefix('STAGED:')), result)
        self.assertEqual(lines[4], 'RECONNECT:1')
        lines = self.run_packets(['ACTIVE:' + 'd'*64, original, 'TICK'])
        self.assertEqual(json.loads(lines[1].removeprefix(prefix)), {
            'request_id': 'c'*32, 'installed_fingerprint': 'd'*64})
        foreign = 'CMD:' + json.dumps({**command, 'device_uid': '01'*6})
        self.assertEqual(self.run_packets([foreign, 'TICK']), ['COMMAND:1', 'RECONNECT:0'])

    def test_automatic_renewal_reports_previous_fingerprint(self):
        prefix = 'PUBLISH:modulinkr/v2/112233445566/7/identity/request:'
        packet, reconnect = self.run_packets(['DUE', 'TICK'])
        self.assertEqual(json.loads(packet.removeprefix(prefix)), {
            'request_id': 'a'*32, 'previous_fingerprint': 'b'*64, 'csr_der': 'YQ=='})
        self.assertEqual(reconnect, 'RECONNECT:0')

    def test_public_trust_requests_chunks_then_reports_prepared_over_the_old_session(self):
        command = {'kind': 'public_tls_trust', 'request_id': 'c'*32, 'device_uid': 'aabbccddeeff',
                   'deployment_id': '112233445566', 'candidate_fingerprint': 'a'*64,
                   'next_root_fingerprint': 'd'*64, 'probe_port': 9443, 'expires_at': 1800003600}
        trigger = 'CMD:' + json.dumps(command)
        renewal = 'CMD:' + json.dumps({'kind': 'certificate_renewal', 'request_id': 'e'*32,
                                      'device_uid': 'aabbccddeeff', 'expected_fingerprint': 'b'*64})
        packets = [payload for _, payload in identity_packets({**command, 'old_ca': 'old-ca', 'next_ca': 'new-ca'})]
        lines = self.run_packets([trigger, 'TICK', *packets, 'TICK', 'PREPARED', renewal, 'TICK', trigger, 'TICK'])
        prefix = 'PUBLISH:modulinkr/v2/112233445566/7/identity/request:'
        self.assertEqual(lines[0], 'COMMAND:1')
        self.assertEqual(json.loads(lines[1].removeprefix(prefix)), {'request_id': 'c'*32, 'trust_state': 'requested'})
        self.assertEqual(lines[2:5], ['TRUST:staged', 'COMMAND:1', 'COMMAND:1'])
        self.assertEqual(json.loads(lines[5].removeprefix(prefix)), {'request_id': 'c'*32, 'trust_state': 'prepared',
            'client_fingerprint': 'b'*64, 'candidate_fingerprint': 'a'*64, 'next_root_fingerprint': 'd'*64})
        self.assertEqual(lines[6], 'RECONNECT:0')


if __name__=='__main__':unittest.main()
