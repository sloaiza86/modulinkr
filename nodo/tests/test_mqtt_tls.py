"""Ejercita el cierre seguro del perfil TLS con respuestas AT controladas."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_mqtt_status import ARDUINO

ROOT=Path(__file__).resolve().parents[1]
HARNESS=r'''
#include <Arduino.h>
#include <vector>
#include <cassert>
#define private public
#include "nbiot.h"
#undef private
#include "../../shared/diagnostic_log.h"
#include "nbiot_error.h"
uint32_t now_ms=100;
constexpr int MBEDTLS_MD_SHA256=1;
const int* mbedtls_md_info_from_type(int) { return &MBEDTLS_MD_SHA256; }
int mbedtls_md(const int*,const unsigned char*,size_t,unsigned char* output) { memset(output,0,32); return 0; }
#include "mqtt_public_ca_file.h"
void delay(uint32_t elapsed) { now_ms += elapsed; }
std::string last_command,sent_data,fail_at,modem_files;
std::vector<std::string> commands;
void HardwareSerial::println(const char* command) { last_command=command; }
void Nbiot::pollMessages() {}
int Nbiot::readByte() { return uart_->read(); }
bool Nbiot::sendAT(const char* command,const char*,uint32_t) {
 commands.emplace_back(command);last_command=command;
 last_response_=last_command=="AT+CCERTLIST" ? modem_files.c_str() : "OK";
 return fail_at.empty()||last_command.find(fail_at)==std::string::npos;
}
bool Nbiot::waitPrompt(char,uint32_t,String&) { return true; }
bool Nbiot::setupCommand(const char* command,const char*,String&,uint32_t timeout,bool,bool) {
 return sendAT(command,"OK",timeout);
}
String Nbiot::readResponse(uint32_t,const char*) {
 if (last_command=="AT+CCERTLIST") return modem_files.c_str();
 if (last_command=="AT+CMQTTSTOP") return "+CMQTTSTOP: 0\r\nOK\r\n";
 return "+CMQTTSTART: 0\r\nOK\r\n";
}
// DRIVER
int main() {
 Nbiot modem;modem.uart_=&Serial;
 using Files=Nbiot::IdentityFiles;
 assert(!modem.sslConfigure(0));assert(commands.empty());
 fail_at="ATE0";assert(!modem.loadClientIdentity("public-certificate","key-placeholder","public-ca","112233445566",0,false,Files::INITIAL));
 assert(sent_data.empty());fail_at="";
 assert(modem.loadClientIdentity("public-certificate","key-placeholder","public-ca","112233445566",0,false,Files::INITIAL));
 assert(modem.lastResponse()=="tls_material_loaded");
 commands.clear();assert(modem.sslConfigure(0));
 bool mutual=false,clock=false,sni=false;
 for(const auto& command:commands) {
  mutual|=command=="AT+CSSLCFG=\"authmode\",0,2";
  clock|=command=="AT+CSSLCFG=\"ignorelocaltime\",0,0";
  sni|=command=="AT+CSSLCFG=\"enableSNI\",0,1";
  assert(command.find("key-placeholder")==std::string::npos);
 }
 assert(mutual&&clock&&sni);
 commands.clear();assert(!modem.mqttBegin("test",false));assert(commands.empty());
 fail_at="authmode";assert(!modem.mqttBegin("test",true));assert(last_command.find("CMQTTSTART")==std::string::npos);
 fail_at="CMQTTSSLCFG";assert(!modem.mqttBegin("test",true));
 fail_at="";assert(modem.mqttBegin("test",true));

 modem_files="\"ml-client-0.pem\"\n\"ml-server-ca-0.pem\"\n\"ml-client-1.pem\"\n\"ml-server-ca-1.pem\"\n\"ml-112233445566.key\"";
 commands.clear();fail_at="CCERTDELE";
 assert(!modem.loadClientIdentity("candidate","key-placeholder","candidate-ca","112233445566",1,false,Files::RENEWAL));
 assert(commands.back()=="AT+CCERTDELE=\"ml-client-1.pem\"");
 commands.clear();fail_at="";
 assert(modem.loadClientIdentity("candidate","key-placeholder","candidate-ca","112233445566",1,false,Files::RENEWAL));
 assert((commands==std::vector<std::string>{"ATE0","AT+CCERTLIST","AT+CCERTDELE=\"ml-client-1.pem\"","AT+CCERTDELE=\"ml-server-ca-1.pem\""}));
 commands.clear();sent_data.clear();
 assert(modem.loadClientIdentity("current","key-placeholder","public-ca","112233445566",0,true,Files::ACTIVE));
 assert((commands==std::vector<std::string>{"ATE0","AT+CCERTLIST"}) && sent_data.empty());
 assert(modem.sslConfigure(0) && commands.back()=="AT+CSSLCFG=\"clientkey\",0,\"ml-112233445566.key\"");
 commands.clear();
 assert(modem.loadPublicServerAuthority("new-ca") && sent_data=="new-ca");
 assert(std::string(modem.server_ca_)=="ml-ca-00000000000000000000.pem");
 assert(modem.sslConfigure(0));
 assert(commands[5]=="AT+CSSLCFG=\"cacert\",0,\"ml-ca-00000000000000000000.pem\"");

 const std::string retired="ml-ca-0123456789abcdef0123.pem";
 commands.clear();
 assert(!modem.removeRetiredPublicAuthority("ml-client-1.pem",true) && commands.empty());
 assert(modem.removeRetiredPublicAuthority(retired,true));
 assert(commands==std::vector<std::string>{"AT+CCERTDELE=\""+retired+"\""});
 fail_at="CCERTDELE";
 modem_files="\r\nERROR\r\n";
 assert(!modem.removeRetiredPublicAuthority(retired,false) && last_command=="AT+CCERTLIST");
 modem_files="\r\n+CCERTLIST: \""+retired+"\"\r\nOK\r\n";
 assert(!modem.removeRetiredPublicAuthority(retired,true));
 modem_files="\r\nOK\r\n";
 assert(modem.removeRetiredPublicAuthority(retired,true));
}
'''


DISCONNECT_HARNESS=r'''
#include <Arduino.h>
#include <cassert>
#include <vector>
#define private public
#include "nbiot.h"
#undef private

enum class Mode { Warm, Cold, StillConnected, NoConfirmation };
Mode mode;
uint32_t now_ms = 0, disconnect_sent = 0, pending_at = 0, released_at = 0;
constexpr uint32_t kReadChunkDelayMs = 5;
std::string last_command, pending_reply;
std::vector<std::string> commands;

void delay(uint32_t elapsed) {
    now_ms += elapsed;
    if (!pending_reply.empty() && now_ms >= pending_at) {
        Serial.reply += pending_reply;
        pending_reply.clear();
    }
}
void HardwareSerial::println(const char* command) {
    last_command = command;
    commands.push_back(last_command);
    if (last_command == "AT+CMQTTDISC=0,60") {
        disconnect_sent = now_ms;
        if (mode == Mode::Cold || mode == Mode::StillConnected) {
            reply += "ERROR\r\n";
        } else {
            reply += "OK\r\n";
            if (mode == Mode::Warm) {
                pending_at = now_ms + 59950;
                pending_reply = "+CMQTTDISC: 0,0\r\n";
            }
        }
    } else if (last_command == "AT+CMQTTDISC?") {
        reply += mode == Mode::Cold ? "ERROR\r\n" : "+CMQTTDISC: 0,0\r\nOK\r\n";
    } else if (last_command == "AT+CMQTTREL=0") {
        assert(pending_reply.empty());
        if (mode == Mode::Warm) assert(now_ms - disconnect_sent >= 59950);
        released_at = now_ms;
        reply += mode == Mode::Cold ? "ERROR\r\n" : "OK\r\n";
    } else if (last_command == "AT+CMQTTSTOP") {
        if (mode == Mode::Cold) reply += "ERROR\r\n";
        else {
            reply += "OK\r\n";
            pending_at = now_ms + 500;
            pending_reply = "+CMQTTSTOP: 0\r\n";
        }
    } else {
        assert(false && "unexpected modem command");
    }
}
namespace diag { void log(const char*,const char*,const char*,const char*,...) {} }
#include "nbiot_error.h"
int Nbiot::readByte() { return uart_->read(); }
void Nbiot::pollMessages() { while (uart_->available()) readByte(); }
// DRIVER
void run(Mode scenario, bool at_startup) {
    mode = scenario;
    now_ms = 100;
    released_at = 0;
    pending_reply.clear();
    Serial.reply.clear();
    commands.clear();
    Nbiot modem;
    modem.uart_ = &Serial;
    if (at_startup) modem.mqttReset();
    else assert(modem.mqttDisconnect() == (mode == Mode::Warm));
    std::vector<std::string> expected{"AT+CMQTTDISC=0,60"};
    if (mode != Mode::Warm) expected.emplace_back("AT+CMQTTDISC?");
    if (mode == Mode::Warm || mode == Mode::Cold) {
        expected.emplace_back("AT+CMQTTREL=0");
        expected.emplace_back("AT+CMQTTSTOP");
    }
    assert(commands == expected);
    if (mode == Mode::Warm) {
        assert(now_ms - released_at >= 500 && pending_reply.empty());
    } else if (mode == Mode::NoConfirmation) {
        assert(now_ms - disconnect_sent >= 65000 && now_ms - disconnect_sent < 65500);
    } else {
        assert(now_ms - disconnect_sent < 1000);
    }
}
int main() {
    for (bool at_startup : {true,false}) {
        for (Mode scenario : {Mode::Warm, Mode::Cold, Mode::StillConnected, Mode::NoConfirmation}) {
            run(scenario, at_startup);
        }
    }
    commands.clear();
    Nbiot modem;
    modem.uart_ = &Serial;
    modem.setOperationWindow(65000);
    ++now_ms;
    assert(!modem.mqttDisconnect());
    assert(commands.empty());
    assert(modem.operationTimeLeft(65000)==64999);
    modem.setOperationWindow(0);
    assert(modem.operationTimeLeft(65000)==65000);
}
'''


class TlsTests(unittest.TestCase):
    def test_reset_waits_for_modem_disconnect_before_release(self):
        source=(ROOT/'src/nbiot.cpp').read_text()
        sections=[
            ('bool Nbiot::mqttReset()', 'bool Nbiot::downloadCertificate('),
            ('Nbiot::MqttState Nbiot::mqttConnectionState()', 'bool Nbiot::mqttPublish('),
            ('bool Nbiot::mqttDisconnect()', 'bool Nbiot::setupCommand('),
            ('bool Nbiot::sendAT(', 'namespace {'),
        ]
        parts=[]
        for start,end in sections:
            first=source.index(start)
            parts.append(source[first:source.index(end,first)])
        with tempfile.TemporaryDirectory(prefix='modulinkr-mqtt-disconnect-') as directory:
            root=Path(directory)
            arduino=ARDUINO.replace('    unsigned length() const', '''
    void reserve(unsigned n) { s.reserve(n); }
    void operator+=(char value) { s+=value; }
    bool endsWith(const char* suffix) const {
        const size_t count=std::strlen(suffix);
        return count<=s.size() && s.compare(s.size()-count, count, suffix)==0;
    }
    unsigned length() const''')
            (root/'Arduino.h').write_text(arduino)
            (root/'test.cpp').write_text(DISCONNECT_HARNESS.replace('// DRIVER','\n'.join(parts)))
            subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-Werror','-DNBIOT_SETUP_TEST',
                            '-I',str(root),'-I',str(ROOT/'src'),str(root/'test.cpp'),'-o',str(root/'test')],check=True)
            subprocess.run([str(root/'test')],check=True)

    def test_required_mutual_tls_no_unverified_fallback_or_key_logging(self):
        driver=(ROOT/'src/nbiot.cpp').read_text()
        start=driver.index('bool Nbiot::downloadCertificate(')
        clock=driver.index('bool Nbiot::setClock(',start)
        begin=driver.index('bool Nbiot::sslConfigure(',clock)
        end=driver.index('bool Nbiot::mqttConnect(',begin)
        with tempfile.TemporaryDirectory(prefix='modulinkr-at-security-') as directory:
            root=Path(directory)
            arduino=ARDUINO.replace('extern std::string last_command;','extern std::string last_command,sent_data;')
            arduino=arduino.replace('size_t write(const uint8_t*, size_t n) { return n; }',
                                    r'size_t write(const uint8_t* p, size_t n) { sent_data.assign(reinterpret_cast<const char*>(p),n); reply+="\r\nOK\r\n"; return n; }')
            arduino=arduino.replace('bool operator==(const char* p)', 'String operator+(const char* p) const { return s+p; }\n    bool operator==(const char* p)')
            arduino=arduino.replace('int indexOf(const char* p) const {','int indexOf(const String& p) const { return indexOf(p.c_str()); }\n    int indexOf(const char* p) const {')
            (root/'Arduino.h').write_text(arduino)
            (root/'esp_timer.h').write_text('#include <Arduino.h>\ninline int64_t esp_timer_get_time() { return int64_t(now_ms)*1000; }\n')
            (root/'mbedtls').mkdir()
            (root/'mbedtls/md.h').write_text('')
            (root/'test.cpp').write_text(HARNESS.replace('// DRIVER',driver[start:clock]+driver[begin:end]))
            result=subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-DNBIOT_SETUP_TEST',
                                   '-I',str(root),'-I',str(ROOT/'src'),str(root/'test.cpp'),'-o',str(root/'test')],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            result=subprocess.run([str(root/'test')],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertNotIn('key-placeholder',result.stdout+result.stderr)


if __name__=='__main__':unittest.main()
