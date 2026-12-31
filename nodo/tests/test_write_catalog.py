"""Comprueba la configuración real y el catálogo binario que consume el gateway."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from test_write_commands import SRC,ARDUINO
sys.path.insert(0,str(SRC.parents[1]/'gateway/pi-service'))
import protocol

class CatalogTests(unittest.TestCase):
    def test_config_functions_and_maximum_catalog(self):
        main=(SRC/'main.cpp').read_text()
        catalog=main[main.index('size_t buildCatalog('):main.index('// ----- ts de captura')]
        writer=(SRC/'write_commands.cpp').read_text()
        signature=writer[writer.index('uint32_t signature('):writer.index('void begin()')]
        raw_source=(SRC/'raw_commands.cpp').read_text()
        raw_signature=raw_source[raw_source.index('uint32_t signature('):raw_source.index('void begin()')]
        harness='''
#include <Arduino.h>
#include <ArduinoJson.h>
#include "write_commands.h"
#include "raw_commands.h"
#include <iostream>
cfg::Config g_cfg;
const char* firmwareIdentity(){return "0.0.79";}
namespace writecmd {
'''+signature+'}\nnamespace rawmodbus {\n'+raw_signature+'}\n'+catalog+'''
int main(){std::string json;std::getline(std::cin,json);char error[256];
 if(!cfg::load(json.c_str(),g_cfg,error,sizeof(error))){std::cout<<error;return 2;}
 uint8_t bytes[2048];const auto n=buildCatalog(bytes,sizeof(bytes),g_cfg);if(!n)return 3;
 for(size_t i=0;i<n;++i)printf("%02x",bytes[i]);
}
'''
        config=dict(schema_version='3.8',node=dict(id=1,type='node',name='Estación'),transport=dict(
            lora=dict(region='EU868',frequency_hz=869525000,sf=7,bw_khz=125,tx_power_dbm=10,network_id=1,max_ttl=4,send_interval_ms=5000,ack_enabled=True,ack_timeout_ms=3000,max_retries=2),
            mesh=dict(relay_enabled=True,beacon_timeout_ms=90000,parent_min_rssi=-100,parent_hysteresis_db=6,parent_missed_frames=3,sn_offer_wait_ms=1000)),
            modbus=dict(baudrate=9600,parity='N',stopbits=1,devices=[]))
        for d in range(4):
            suffix = str(d) if d else ''
            device=dict(name='módulo'+str(d),slave_id=d+1,reads=[dict(id='temp'+suffix,name='Temperatura',function='read_input_registers',address=0,type='int16'),dict(id='hum'+suffix,name='Humedad',function='read_input_registers',address=1,type='uint16')],writes=[])
            for i,fn in enumerate(['write_single_coil','write_multiple_coils','write_single_register','write_multiple_registers']):
                entry=dict(id='action'+str(i),name='Acción'+str(i),function=fn,address=i*2,count=1)
                if i>=2:entry['type']='uint16'
                device['writes'].append(entry)
            config['modbus']['devices'].append(device)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'Arduino.h').write_text(ARDUINO);(root/'test.cpp').write_text(harness)
            library=SRC.parent/'.pio/libdeps/atom-lite/ArduinoJson/src'
            subprocess.run(['clang++','-std=c++17','-Wno-deprecated-declarations','-DARDUINOJSON_ENABLE_ARDUINO_STRING=0','-DARDUINOJSON_ENABLE_ARDUINO_STREAM=0','-DARDUINOJSON_ENABLE_ARDUINO_PRINT=0','-I',tmp,'-I',str(SRC),'-I',str(library),str(root/'test.cpp'),str(SRC/'config.cpp'),'-o',str(root/'test')],check=True)
            def run():return subprocess.run([str(root/'test')],input=json.dumps(config)+'\n',text=True,capture_output=True)
            result=run();self.assertEqual(result.returncode,0,result.stdout)
            duplicate = config['modbus']['devices'][1]['reads'][0]
            duplicate['id'] = 'temp'
            rejected = run()
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("duplicate read id 'temp'", rejected.stdout)
            duplicate['id'] = 'temp1'
            devices = config['modbus']['devices']
            config['modbus']['devices'] = [dict(devices[0], reads=[], writes=[])]
            empty = run()
            self.assertEqual(empty.returncode, 0, empty.stdout)
            self.assertEqual(protocol.parse_catalog(bytes.fromhex(empty.stdout))['reads'], [])
            config['modbus']['devices'] = devices
            config['node']['type']='super_node'
            config['transport']['nbiot']=dict(apn='iot',relay_enabled=True,relay_queue_max=128)
            config['transport']['mqtt']=dict(host='mqtt.example.test',port=8883,tls=True,authentication='client_certificate')
            self.assertEqual(run().returncode,0)
            config['transport']['mqtt']['tls']=False
            self.assertEqual(run().returncode,2)
            config['transport']['mqtt']['tls']=True
            config['transport']['mqtt']['password']='placeholder'
            self.assertEqual(run().returncode,2)
            del config['transport']['mqtt']['password']
            config['transport']['mqtt']['port']=0
            self.assertEqual(run().returncode,2)
            config['transport']['mqtt']['port']=8883
            config['transport']['nbiot']['mqtt_broker']='mqtt.example.test'
            self.assertEqual(run().returncode,2)
            del config['transport']['nbiot']['mqtt_broker']
            del config['transport']['mqtt']
            self.assertEqual(run().returncode,2)
            config['node']['type']='node'
            del config['transport']['nbiot']
            config['transport']['mqtt']=dict(host='mqtt.example.test',port=1883,tls=False)
            self.assertEqual(run().returncode,2)
            del config['transport']['mqtt']
            device=config['modbus']['devices'][0]
            for invalid in (0,248,True,1.5):
                device['slave_id']=invalid
                self.assertEqual(run().returncode,2)
            device['slave_id']=2
            self.assertEqual(run().returncode,2)
            device['slave_id']=1
            device['addressing']=dict(default_slave_id=1,desired_slave_id=1)
            self.assertEqual(run().returncode,2)
            del device['addressing']
            entry = config['modbus']['devices'][0]['writes'][0]
            for label in ('°C', '% HR', 'm/s²', 'µµµµ'):
                entry['unit'] = label
                encoded = run()
                self.assertEqual(encoded.returncode, 0, encoded.stdout)
                announced = protocol.parse_catalog(bytes.fromhex(encoded.stdout))
                self.assertEqual(announced['writes'][0]['unit'], label)
            for label in ('µµµµµ', '123456789', 'bad\\nunit'):
                entry['unit'] = label
                self.assertEqual(run().returncode, 2)
            entry['unit'] = 'V'
            for version in ('3.0','3.1','3.2','3.3','3.4','3.5'):
                config['schema_version']=version;self.assertEqual(run().returncode,2)
            config['schema_version']='3.8'
            for value in (True,False):
                config['modbus']['debug']=value;self.assertEqual(run().returncode,2)
            config['modbus'].pop('debug')
            config['modbus']['devices'][0]['poll_interval_ms']=1000;self.assertEqual(run().returncode,2)
            config['modbus']['devices'][0].pop('poll_interval_ms')
            decoded=protocol.parse_catalog(bytes.fromhex(result.stdout));self.assertNotIn('error',decoded)
            self.assertTrue(decoded['write_capable']);self.assertEqual(len(decoded['writes']),16)
            self.assertEqual(decoded['writes'][-1]['device'],3)
            self.assertEqual(decoded['node_name'],'Estación')
            self.assertEqual(decoded['writes'][-1]['device_name'],'módulo3')
            self.assertEqual(decoded['writes'][-1]['name'],'Acción3')
            self.assertEqual(decoded['writes'][1]['function'],'write_multiple_coils')
            operation=config['modbus']['devices'][0]['writes'][2]
            operation['ui']=dict(kind='select',description='Selecciona el modo de operación.',read_ids=['hum'],options=[dict(value=0,label='Automático'),dict(value=1,label='Manual')])
            result=run();self.assertEqual(result.returncode,0,result.stdout)
            decoded=protocol.parse_catalog(bytes.fromhex(result.stdout))
            self.assertEqual(decoded['writes'][2]['read_channels'],[1])
            self.assertEqual(decoded['writes'][2]['ui']['options'][1]['label'],'Manual')
            self.assertEqual(decoded['writes'][2]['ui']['description'],'Selecciona el modo de operación.')
            previous_signature=decoded['writes'][2]['read_signature']
            config['modbus']['devices'][0]['reads'][1]['unit']='mV'
            result=run();self.assertEqual(result.returncode,0,result.stdout)
            changed=protocol.parse_catalog(bytes.fromhex(result.stdout))
            self.assertNotEqual(changed['writes'][2]['read_signature'],previous_signature)
            operation['ui']=dict(description='á'*150)
            while len(json.dumps(operation['ui'],ensure_ascii=False,separators=(',',':')).encode()) < 320:
                operation['ui']['description']+='a'
            result=run();self.assertEqual(result.returncode,0,result.stdout)
            decoded=protocol.parse_catalog(bytes.fromhex(result.stdout))
            self.assertEqual(decoded['writes'][2]['ui'],operation['ui'])
            operation['ui']['description']+='a'
            self.assertEqual(run().returncode,2)
            for ui in (dict(kind='select',options=[]),dict(kind='action',value=0.5),dict(read_ids=['unknown']),
                       dict(description=1),dict(description=True),dict(description=[]),dict(description={}),
                       dict(min=10,max=0),dict(step=0),dict(kind='switch'),dict(kind=5),
                       dict(kind='select',options=[dict(value=1,label='A'),dict(value=1,label='B')]),
                       dict(labels=['x']),dict(advanced='yes'),dict(note='x'*400)):
                operation['ui']=ui;self.assertEqual(run().returncode,2,ui)
            operation.pop('ui')
            device=config['modbus']['devices'][0]
            device['reads'][1].update(function='read_holding_registers',address=4)
            result=run();self.assertEqual(result.returncode,0,result.stdout)
            self.assertEqual(protocol.parse_catalog(bytes.fromhex(result.stdout))['writes'][2]['read_channels'],[1])
            operation['ui']=dict(kind='action',value=1)
            self.assertEqual(protocol.parse_catalog(bytes.fromhex(run().stdout))['writes'][2]['read_channels'],[])
            operation['ui']['read_ids']=['hum']
            self.assertEqual(protocol.parse_catalog(bytes.fromhex(run().stdout))['writes'][2]['read_channels'],[1])
            operation.pop('ui')
            other=devices[1]
            original=other['reads']
            other['reads']=[dict(id='temp1',name='Salida A',function='read_coils',address=3),
                            dict(id='hum1',name='Salida B',function='read_coils',address=2)]
            coils=other['writes'][1]
            coils['count']=2
            def channels():
                result=run()
                self.assertEqual(result.returncode,0,result.stdout)
                return protocol.parse_catalog(bytes.fromhex(result.stdout))['writes'][5]['read_channels']
            self.assertEqual(channels(),[3,2])
            other['reads'][0]['address']=4
            self.assertEqual(channels(),[])
            other['reads'][0]['address']=2
            coils['count']=1
            self.assertEqual(channels(),[])
            coils['count']=2
            coils['ui']=dict(read_ids=['temp1','hum1'])
            self.assertEqual(channels(),[2,3])
            coils['ui']['read_ids']=['temp1','temp1']
            self.assertEqual(run().returncode,2)
            coils.pop('ui')
            coils['count']=1
            other['reads']=original
            device['reads'][1]['scale']=0.5
            result=run();self.assertEqual(result.returncode,0,result.stdout)
            self.assertEqual(protocol.parse_catalog(bytes.fromhex(result.stdout))['writes'][2]['read_channels'],[])
            entry=config['modbus']['devices'][0]['writes'][0]
            for fn in ('mask_write_register','read_write_multiple_registers'):
                entry['function']=fn;self.assertEqual(run().returncode,2)
            entry['function']='write_single_coil'
            for count in (0,126,257,True,"2"):
                entry['count']=count;self.assertEqual(run().returncode,2)
            entry['count']=1;entry['scale']=0;self.assertEqual(run().returncode,2)
            entry['scale']=1

            good_read=dict(id='temp',name='Temperatura',function='read_input_registers',
                           address=65535,type='int16')
            device['reads'][0]=good_read
            self.assertEqual(run().returncode,0)
            for count in (None,0,-1,257,True,1.5,'1'):
                with self.subTest(read_count=count):
                    device['reads'][0]=dict(good_read,count=count)
                    self.assertEqual(run().returncode,2)
            read32=dict(good_read,address=65534,type='uint32',count=2,byte_order='ABCD')
            device['reads'][0]=read32
            self.assertEqual(run().returncode,0)
            for invalid_read in (dict(read32,address=65535),dict(read32,count=258),
                                 dict(read32,count=1),dict(good_read,function='write_single_register')):
                with self.subTest(read=invalid_read):
                    device['reads'][0]=invalid_read
                    self.assertEqual(run().returncode,2)
            bit_read=dict(id='temp',name='Estado',function='read_coils',address=65535,count=1)
            device['reads'][0]=bit_read
            self.assertEqual(run().returncode,0)
            device['reads'][0]=dict(bit_read,count=2)
            self.assertEqual(run().returncode,2)

            config['modbus']['devices'] = [dict(name='gps',slave_id=1,reads=[
                dict(id=key,name=key,function='read_input_registers',address=i*2,count=2,type='float32',byte_order='ABCD')
                for i,key in enumerate(('gps_lat','gps_lon','gps_fix'))])]
            location = dict(initial=dict(latitude=40.4,longitude=-3.7),source='modbus',modbus=dict(
                slave_id=1,latitude_read_id='gps_lat',longitude_read_id='gps_lon',fix_read_id='gps_fix',valid_fix_values=[1],max_age_s=60))
            config['node']['location'] = location
            result=run(); self.assertEqual(result.returncode,0,result.stdout)
            decoded=protocol.parse_catalog(bytes.fromhex(result.stdout))
            self.assertEqual(decoded['location'],location)
            self.assertEqual(decoded['schemas'],'3.8')
            import copy
            for key,value in (('latitude_read_id','missing'),('longitude_read_id','gps_lat'),('slave_id',2),
                              ('max_age_s',True),('max_age_s',0),('valid_fix_values',[True]),('valid_fix_values',[1,1])):
                broken=copy.deepcopy(location); broken['modbus'][key]=value
                config['node']['location']=broken
                self.assertEqual(run().returncode,2,(key,value))
            for initial in (dict(latitude=91,longitude=0),dict(latitude=0,longitude=-181),
                            dict(latitude=True,longitude=0),dict(latitude='40',longitude=0)):
                config['node']['location']=dict(source='fixed',initial=initial)
                self.assertEqual(run().returncode,2,initial)
            config['node']['location']=dict(source='fixed',initial=dict(latitude=0,longitude=0))
            result=run();self.assertEqual(result.returncode,0,result.stdout)
            self.assertEqual(protocol.parse_catalog(bytes.fromhex(result.stdout))['location'],config['node']['location'])
            config['schema_version']='3.6'
            self.assertEqual(run().returncode,2)

if __name__=='__main__':unittest.main()
