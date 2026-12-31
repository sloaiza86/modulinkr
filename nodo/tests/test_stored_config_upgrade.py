import json
from pathlib import Path
import subprocess
import tempfile
import unittest


class StoredConfigUpgradeTests(unittest.TestCase):
    def test_normalization_is_memory_only_and_keeps_identity(self):
        source = Path(__file__).resolve().parents[1]/'src'
        library = source.parent/'.pio/libdeps/atom-lite/ArduinoJson/src'
        program = r'''
#include "stored_config_upgrade.h"
#include <iostream>
#include <string>
int main() {
    std::string input; std::getline(std::cin,input);
    char* text = static_cast<char*>(malloc(input.size()+1));
    memcpy(text,input.c_str(),input.size()+1); size_t size=input.size();
    storedconfig::normalize(text,size);
    std::cout.write(text,size); free(text);
}
'''
        old = dict(schema_version='3.3',node=dict(id=7,device_uid='aaaaaaaaaaaa'),transport=dict(lora=dict(network_id=1),mesh=dict(max_ttl=6,relay_enabled=False)),modbus=dict(devices=[dict(addressing=dict(default_slave_id=1,desired_slave_id=5),reads=[dict(id='t',unit='C')],writes=[dict(id='h',unit='%RH')])]))
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'test.cpp').write_text(program)
            subprocess.run(['clang++','-std=c++17','-I',str(source),'-I',str(library),str(root/'test.cpp'),'-o',str(root/'test')],check=True,capture_output=True)
            run=lambda data: json.loads(subprocess.run([str(root/'test')],input=json.dumps(data)+'\n',text=True,capture_output=True,check=True).stdout)
            result=run(old)
            self.assertEqual(result['schema_version'],'3.8')
            self.assertEqual(result['transport']['lora']['max_ttl'],6)
            self.assertNotIn('max_ttl',result['transport']['mesh'])
            self.assertEqual(result['node'],old['node'])
            self.assertEqual(result['modbus']['devices'][0]['reads'][0]['unit'],'°C')
            self.assertEqual(result['modbus']['devices'][0]['slave_id'],5)
            self.assertNotIn('addressing',result['modbus']['devices'][0])
            self.assertEqual(run(result),result)
            current_saved=dict(schema_version='3.6',node=dict(id=7,location=dict(source='fixed',initial=dict(latitude=0,longitude=0))),
                               transport=dict(lora=dict(max_ttl=6),mesh={}),modbus=dict(devices=[dict(slave_id=1,reads=[])]))
            normalized=run(current_saved)
            self.assertEqual(normalized['schema_version'],'3.8')
            self.assertEqual(normalized['node'],current_saved['node'])
            self.assertEqual(current_saved['schema_version'],'3.6')
            supernode=dict(schema_version='3.4',node=dict(id=3,type='super_node'),transport=dict(lora=dict(max_ttl=6),mesh={},nbiot=dict(apn='iot',mqtt_broker='mqtt.example.test',mqtt_port=8883,tls=True,relay_enabled=True)),modbus=dict(devices=[]))
            converted=run(supernode)
            self.assertEqual(converted['transport']['mqtt'],dict(host='mqtt.example.test',port=8883,tls=True,authentication='client_certificate'))
            self.assertEqual(converted['transport']['nbiot'],dict(apn='iot',relay_enabled=True))
            supernode['transport']['mqtt']=dict(host='different.example.test')
            self.assertEqual(run(supernode),supernode)
            saved=dict(schema_version='3.5',transport=dict(lora=dict(max_ttl=4),mesh={}),modbus=dict(devices=[dict(addressing=dict(default_slave_id=1,desired_slave_id=7),reads=[])]))
            self.assertEqual(run(saved)['modbus']['devices'][0]['slave_id'],7)
            saved['modbus']['devices'][0]['slave_id']=8
            self.assertEqual(run(saved),saved)
            old['transport']['lora']['max_ttl']=4
            self.assertEqual(run(old),old)
