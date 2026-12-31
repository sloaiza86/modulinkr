"""Comprueba en el servicio real la asociación entre el lote y el recibo de almacenamiento."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from identity_fixture import CPP as IDENTITY_CPP
from test_mqtt_status import ARDUINO, FREERTOS


SRC = Path(__file__).resolve().parents[1] / "src"
PAYLOAD = '{"samples":[{"v":[1,null]}]}'
HARNESS = r'''
#include <Arduino.h>
#include <cassert>
#include <mutex>
#include <string>
#include <vector>
#define private public
#include "nbiot_service.h"
#undef private
uint32_t now_ms = 10;
std::string last_command;
std::vector<std::string> subscriptions;
std::string refuse;
unsigned other_messages = 0;
bool queue_full = false;
std::string copied;

bool Nbiot::mqttSubscribe(const char* topic) {
    subscriptions.emplace_back(topic);
    return refuse != topic;
}
bool MqttIdentityTransport::receive(const char*, const char*) { ++other_messages; return false; }
int enqueue_fixture(const void* pointer) {
    if (queue_full) return 0;
    const auto* item = static_cast<const NbiotService::PubItem*>(pointer);
    copied = item->json;
    free(item->json);
    return pdTRUE;
}

int main() {
    NbiotService svc;
    svc.state_ = NbiotService::State::READY;
    svc.mqtt_state_ = Nbiot::MqttState::CONNECTED;
    svc.registration_state_ = Nbiot::CeregStatus::REGISTERED_HOME;
    svc.telemetry_queue_ = reinterpret_cast<QueueHandle_t>(1);
    send_item = enqueue_fixture;
    svc.cfg_.topic_commands = "modulinkr/v2/010203040506/2/cmd";
    const char* topic = "modulinkr/v2/010203040506/2/telemetry/receipt";
    strcpy(svc.receipt_topic_, topic);
    assert(svc.subscribeApplicationTopics());
    assert(subscriptions.size()==2 && subscriptions[0]==svc.cfg_.topic_commands && subscriptions[1]==topic);
    refuse = topic;
    assert(!svc.subscribeApplicationTopics());
    const std::string payload = R"(@PAYLOAD@)";
    const std::string digest = "@SHA@";
    assert(!svc.publish(payload.c_str(),0,15) && !svc.publish("",4,15));
    assert(!svc.publish(payload.c_str(),4,0) && !svc.publish(std::string(1025,'x').c_str(),4,15));
    assert(!svc.storedBatchMask(4) && !svc.batchPublishFinished(4));
    assert(svc.publish(payload.c_str(),4,15) && copied==payload && !svc.batchPublishFinished(4));
    assert(!svc.startBatchPublish(5) && svc.startBatchPublish(4) && !svc.startBatchPublish(4));
    auto receive = [&](const char* subject,const std::string& schema,const std::string& fingerprint,
                       const std::string& mask) {
        const std::string json="{\"schema_version\":\""+schema+"\",\"digest\":\""+fingerprint+"\",\"stored_mask\":"+mask+"}";
        NbiotService::messageReceived(subject,json.c_str(),&svc);
    };
    receive("modulinkr/v2/010203040506/3/telemetry/receipt","4.0",digest,"1");
    assert(other_messages==1);
    NbiotService::messageReceived(topic,"[]",&svc);
    for(const char* mask:{"0","-1","16","65536","\"1\"","true","1.0","null"})
        receive(topic,"4.0",digest,mask);
    receive(topic,"4.1",digest,"1");
    receive(topic,"4.0",digest+"0","1");
    receive(topic,"4.0",std::string(64,'F'),"1");
    receive(topic,"4.0",std::string(64,'0'),"1");
    assert(!svc.storedBatchMask(4) && other_messages==1);
    svc.state_=NbiotService::State::MQTT_CONNECT;
    assert(!svc.batchPublishFinished(4));
    receive(topic,"4.0",digest,"5");
    receive(topic,"4.0",digest,"1");
    receive(topic,"4.0",digest,"8");
    assert(svc.storedBatchMask(4)==13 && !svc.storedBatchMask(5) && !svc.batchPublishFinished(4));
    svc.setBatchState(4,NbiotService::BatchState::FINISHED);
    assert(svc.batchPublishFinished(4));
    queue_full=true;
    assert(!svc.publish("{}",5,65535) && svc.storedBatchMask(4)==13);
    queue_full=false;
    svc.state_=NbiotService::State::READY;
    assert(svc.publish("{}",5,65535) && !svc.storedBatchMask(4) && !svc.storedBatchMask(5));
    receive(topic,"4.0",digest,"65535");
    svc.setBatchState(4,NbiotService::BatchState::FINISHED);
    assert(!svc.storedBatchMask(5) && !svc.batchPublishFinished(5));
    svc.state_=NbiotService::State::BACKOFF;
    assert(svc.batchPublishFinished(5) && !svc.startBatchPublish(5));
    receive(topic,"4.0","@EMPTY_OBJECT_SHA@","65535");
    assert(svc.storedBatchMask(5)==65535 && !svc.delivery_receipt_pending_);
}
'''


class StorageReceiptTests(unittest.TestCase):
    def test_exact_payload_and_publication_lifecycle(self):
        dependency = os.environ.get("MODULINKR_TEST_MBEDTLS")
        if not dependency:
            self.skipTest("Se requiere mbedTLS nativo mediante MODULINKR_TEST_MBEDTLS.")
        dependency = Path(dependency)
        compiler = shutil.which("clang++") or shutil.which("g++")
        self.assertIsNotNone(compiler)
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            (temp / "Arduino.h").write_text(ARDUINO)
            (temp / "esp_timer.h").write_text("#include <Arduino.h>\ninline int64_t esp_timer_get_time(){return 10000;}")
            rtos = temp / "freertos"
            rtos.mkdir()
            (rtos / "FreeRTOS.h").write_text(FREERTOS)
            for name in ("task.h","queue.h"):
                (rtos / name).write_text('#include "FreeRTOS.h"\n')
            code = HARNESS.replace("@PAYLOAD@",PAYLOAD).replace("@SHA@",hashlib.sha256(PAYLOAD.encode()).hexdigest())
            code = code.replace("@EMPTY_OBJECT_SHA@",hashlib.sha256(b"{}").hexdigest())
            source = temp / "receipt.cpp"
            source.write_text(IDENTITY_CPP + code)
            binary = temp / "receipt"
            link = "-Wl,-dead_strip" if sys.platform=="darwin" else "-Wl,--gc-sections"
            subprocess.run([compiler,"-std=c++17","-ffunction-sections","-fdata-sections",link,
                "-I",str(temp),"-I",str(SRC),"-I",str(dependency/"include"),
                "-I",str(SRC.parent/".pio/libdeps/atom-lite/ArduinoJson/src"),str(source),
                str(SRC/"nbiot_service.cpp"),str(dependency/"library/libmbedcrypto.a"),"-o",str(binary)],check=True)
            subprocess.run([str(binary)],check=True)
