import assert from 'node:assert/strict'
import test from 'node:test'
import { normalizeNodeConfiguration, nodeConfigurationSchema } from '../src/lib/node-configuration.ts'

test('el archivo interno se convierte sin mutar la identidad ni las opciones originales', () => {
  const saved = { schema_version:'3.3', node:{id:7,device_uid:'aaaaaaaaaaaa'}, transport:{lora:{network_id:1},mesh:{max_ttl:6,relay_enabled:false}}, modbus:{devices:[{reads:[{id:'t',unit:'C'}],writes:[{id:'h',unit:'%RH',ui:{confirm:true}}]}]} }
  const before = structuredClone(saved), result = normalizeNodeConfiguration(saved)
  assert.equal(result.schema_version,nodeConfigurationSchema)
  assert.equal(result.transport.lora.max_ttl,6)
  assert.equal(result.transport.mesh.max_ttl,undefined)
  assert.equal(result.transport.mesh.relay_enabled,false)
  assert.deepEqual(result.node,saved.node)
  assert.equal(result.modbus.devices[0].reads[0].unit,'°C')
  assert.equal(result.modbus.devices[0].writes[0].unit,'% HR')
  assert.deepEqual(result.modbus.devices[0].writes[0].ui,{confirm:true})
  assert.deepEqual(saved,before)
})
test('dos ubicaciones de TTL que discrepan no se resuelven silenciosamente', () => {
  assert.throws(() => normalizeNodeConfiguration({schema_version:'3.3',transport:{lora:{max_ttl:4},mesh:{max_ttl:6}}}),/conflicting-network-ttl/)
})
test('el contrato actual no interpreta etiquetas como abreviaturas de otra unidad', () => {
  const current = {schema_version:'3.8',transport:{lora:{max_ttl:6},mesh:{}},modbus:{devices:[{reads:[{unit:'C'}]}]}}
  assert.deepEqual(normalizeNodeConfiguration(current),current)
})

test('la ubicación importada se conserva al normalizar el archivo interno sin mutarlo', () => {
  const location = {source:'modbus',initial:{latitude:40,longitude:-3},modbus:{slave_id:1,latitude_read_id:'gps_lat',longitude_read_id:'gps_lon',max_age_s:60}}
  const saved = {schema_version:'3.6',node:{id:7,location},transport:{lora:{max_ttl:4},mesh:{}},modbus:{devices:[]}}
  const before = structuredClone(saved), result = normalizeNodeConfiguration(saved)
  assert.equal(result.schema_version,'3.8')
  assert.deepEqual(result.node.location,location)
  assert.deepEqual(saved,before)
})

test('MQTT compartido se separa del módem sin cambiar el documento guardado', () => {
  const saved = {schema_version:'3.4',node:{type:'super_node',id:3},transport:{lora:{max_ttl:6},mesh:{},nbiot:{apn:'iot',relay_enabled:true,mqtt_broker:'mqtt.example.test',mqtt_port:8883,tls:true}}}
  const before = structuredClone(saved), result = normalizeNodeConfiguration(saved)
  assert.equal(result.schema_version,'3.8')
  assert.deepEqual(result.transport.mqtt,{host:'mqtt.example.test',port:8883,tls:true,authentication:'client_certificate'})
  assert.deepEqual(result.transport.nbiot,{apn:'iot',relay_enabled:true})
  assert.deepEqual(saved,before)
  assert.deepEqual(normalizeNodeConfiguration(result),result)
  assert.throws(() => normalizeNodeConfiguration({...saved,transport:{...saved.transport,mqtt:{host:'different.example.test'}}}),/conflicting-network-mqtt/)
})

test('la dirección única conserva el destino efectivo del archivo anterior sin mutarlo', () => {
  for (const version of ['3.3','3.4','3.5']) {
    const saved={schema_version:version,transport:{lora:{max_ttl:4},mesh:{}},modbus:{devices:[{name:'Sensor',addressing:{default_slave_id:1,desired_slave_id:5,change_function:'write_single_register',change_address:257},reads:[],writes:[]}]}}
    const before=structuredClone(saved), result=normalizeNodeConfiguration(saved)
    assert.equal(result.modbus.devices[0].slave_id,5)
    assert.equal(result.modbus.devices[0].addressing,undefined)
    assert.deepEqual(saved,before)
    saved.modbus.devices[0].slave_id=6
    assert.throws(()=>normalizeNodeConfiguration(saved),/conflicting-modbus-address/)
  }
})
