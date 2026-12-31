import assert from 'node:assert/strict'
import test from 'node:test'
import {applyLocationValues,hasPosition,locationBounds,locationValues,validateNodeLocation} from '../src/lib/node-location.ts'
import {buildNodeExample,importNodeExample} from '../src/review/settings-model.ts'

const location={source:'modbus',initial:{latitude:40,longitude:-3},modbus:{slave_id:1,latitude_read_id:'gps_lat',longitude_read_id:'gps_lon',fix_read_id:'gps_fix',valid_fix_values:[1],max_age_s:60}}
const config=()=>({schema_version:'3.7',node:{id:7,name:'Equipo',type:'node',location:structuredClone(location)},transport:{lora:{max_ttl:4},mesh:{}},modbus:{devices:[{name:'gps',slave_id:1,reads:['gps_lat','gps_lon','gps_fix'].map((id,address)=>({id,name:id,function:'read_input_registers',address,type:'uint16'}))}]}})

test('la ubicación GPS conserva asociaciones y valores al importar y reconstruir el JSON',()=>{
  const before=config(), imported=importNodeExample(before)
  const result=buildNodeExample(imported.values,imported.devices,imported.base)
  assert.deepEqual(result.node.location,before.node.location)
  assert.deepEqual(validateNodeLocation(result),{})
  assert.deepEqual(before,config())
})
test('una coordenada vacía no se convierte silenciosamente en cero',()=>{
  const values=locationValues(location), node={}
  values['f-location-latitude']=''
  applyLocationValues(node,values)
  assert.ok(Number.isNaN(node.location.initial.latitude))
  assert.ok(validateNodeLocation({...config(),node})['f-location-latitude'])
  values['f-location-latitude']='0';applyLocationValues(node,values)
  assert.equal(node.location.initial.latitude,0)
})
test('las referencias GPS ambiguas, el fix y la vigencia se validan antes de enviar',()=>{
  const current=config()
  current.node.location.modbus.longitude_read_id='gps_lat'
  assert.ok(validateNodeLocation(current)['f-location-longitude-read'])
  current.node.location.modbus.longitude_read_id='gps_lon'
  current.modbus.devices.push(structuredClone(current.modbus.devices[0]))
  assert.ok(validateNodeLocation(current)['f-location-latitude-read'])
  current.modbus.devices.pop()
  current.node.location.modbus.valid_fix_values=[NaN]
  current.node.location.modbus.max_age_s=0
  assert.ok(validateNodeLocation(current)['f-location-fix-values'])
  assert.ok(validateNodeLocation(current)['f-location-max-age'])
})
test('la fuente fija elimina la asociación GPS y la opción sin configurar elimina el bloque',()=>{
  const values=locationValues(location),node={}
  values['f-location-source']='fixed';applyLocationValues(node,values)
  assert.deepEqual(node.location,{initial:location.initial,source:'fixed'})
  values['f-location-source']='none';applyLocationValues(node,values)
  assert.equal(node.location,undefined)
})
test('el encuadre admite cero y el antimeridiano sin inventar posiciones ausentes',()=>{
  const nodes=[{device_uid:'one',status:'gps',latitude:0,longitude:179},{device_uid:'two',status:'fixed',latitude:1,longitude:-179},{device_uid:'none',status:'unconfigured',latitude:null,longitude:null}]
  assert.equal(hasPosition(nodes[2]),false)
  assert.deepEqual(locationBounds(nodes),[[179,0],[181,1]])
  assert.deepEqual(locationBounds([{status:'fixed',latitude:0,longitude:0}]),[[0,0],[0,0]])
  assert.equal(locationBounds([nodes[2]]),null)
})

test('el conflicto conserva en el encuadre solo las posiciones verificadas', () => {
  const verified = {status:'fixed', latitude:40, longitude:-3, identity_conflict:true}
  const unverified = {status:'identity_conflict', latitude:null, longitude:null, identity_conflict:true}
  assert.deepEqual(locationBounds([verified, unverified]), [[-3, 40], [-3, 40]])
  assert.equal(locationBounds([unverified]), null)
})
