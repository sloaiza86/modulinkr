"""Verifica captura del prompt, fragmentación y exclusión de ecos AT."""
from pathlib import Path
import subprocess
import tempfile
import unittest

SRC=Path(__file__).resolve().parents[1]/'src'
class SerialErrorTest(unittest.TestCase):
    def test_capture_and_output(self):
        driver=(SRC/'nbiot.cpp').read_text()
        wait=driver[driver.index('bool Nbiot::waitPrompt('):driver.index('bool Nbiot::mqttSubscribe(')]
        download=driver[driver.index('bool Nbiot::downloadCertificate('):driver.index('bool Nbiot::loadClientIdentity(')]
        source=r'''
#include <string>
#include <cstdint>
#include <cstdarg>
#include <cstdio>
#include <cassert>
std::string output;
namespace diag {
void log(const char* level,const char*,const char*,const char* fmt,...) {
 assert(std::string(level)=="ERROR");
 char text[1024]; va_list args; va_start(args,fmt); vsnprintf(text,sizeof(text),fmt,args); va_end(args);
 output+=text;output+='\n';
}}
#include "nbiot_error.h"
uint32_t now=0; uint32_t millis(){return now;} void delay(uint32_t n){now+=n;}
constexpr uint32_t kReadChunkDelayMs=5;
struct String:std::string { using std::string::operator=; };
struct Stream {
 std::string data; size_t pos=0;
 int available(){return pos<data.size();}
 int read(){return available()?data[pos++]:-1;}
 void println(const char*) {}
 size_t write(const uint8_t*,size_t n){return n;}
};
struct Nbiot {
 Stream* uart_;
 String last_response_;
 uint32_t operation_budget=UINT32_MAX;
 uint32_t operationTimeLeft(uint32_t limit) const {
   return limit<operation_budget?limit:operation_budget;
 }
 void pollMessages() {}
 int readByte(){return uart_->read();}
 bool waitPrompt(char target,uint32_t timeout,String& response);
 bool downloadCertificate(const char*,const char*);
 bool readCertificateResult(uint32_t);
};
// WAIT
// DOWNLOAD
int main(){
 Stream serial;String response;Nbiot modem{&serial, {}};
 serial.data="\r\n+CME ERROR: 515\r\n";
 assert(!modem.waitPrompt('>',100,response));
 assert(response==serial.data);
 serial={"\r\n>"};assert(modem.waitPrompt('>',100,response));
 serial={""};assert(!modem.waitPrompt('>',100,response));assert(response.empty());
 const uint32_t started=now;
 modem.operation_budget=19;
 assert(!modem.waitPrompt('>',100,response) && now-started==19);
 modem.operation_budget=UINT32_MAX;
 logNbiotError("payload",response.c_str());assert(output.find("no_response")!=output.npos);
 output.clear();
 logNbiotError("connect","AT+CMQTTCONNECT=secret\r\n+CME ERROR: 515\r\n");
 assert(output.find("secret")==output.npos && output.find("+CME ERROR: 515")!=output.npos);
 output.clear();
 const std::string longReply(450,'x');logNbiotError("publish",longReply.c_str());
 assert(output.find("part=3")!=output.npos);
 size_t count=0;for(char c:output)if(c=='x')++count;assert(count==450);
 for (const char* reply : {"\r\n>echo-SYNTHETIC-TLS-MATERIAL-OK\r\n+CME ERROR: 515\r\n",
                           "\r\n>echo-SYNTHETIC-TLS-MATERIAL-OK\r\n",
                           "\r\nmissing prompt SYNTHETIC-TLS-MATERIAL\r\n"}) {
   serial={reply};output.clear();
   assert(!modem.downloadCertificate("test.key","SYNTHETIC-TLS-MATERIAL"));
   assert(output.find("SYNTHETIC")==output.npos && output.find("tls_material_")!=output.npos);
   assert(modem.last_response_.find("SYNTHETIC")==output.npos);
 }
 serial={"\r\n>echo-SYNTHETIC-TLS-MATERIAL\r\n\r\nOK\r\n"};output.clear();
 assert(modem.downloadCertificate("test.key","SYNTHETIC-TLS-MATERIAL"));
 assert(output.empty() && modem.last_response_=="tls_material_loaded");
 serial={"\r\n>\r\nOK\r\n"};output.clear();
 modem.operation_budget=6999;
 assert(!modem.downloadCertificate("test.key","SYNTHETIC-TLS-MATERIAL"));
 assert(serial.pos==0 && output.empty());
}
'''.replace('// WAIT',wait).replace('// DOWNLOAD',download)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td);(path/'test.cpp').write_text(source)
            subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-Werror','-I'+str(SRC),str(path/'test.cpp'),'-o',str(path/'test')],check=True)
            subprocess.run([str(path/'test')],check=True)

if __name__=='__main__':unittest.main()
