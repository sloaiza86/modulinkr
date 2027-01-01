import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { applyPreview, draftSnapshot, draftContext } from '../src/review/modbus-assistant-model.ts'
import { createDevice, deviceConfig, importOperation, operationConfig } from '../src/review/settings-model.ts'

const catalog = JSON.parse(readFileSync(new URL('../src/review/admin-fields.es.json',import.meta.url),'utf8'))
const values = Object.fromEntries(Object.entries(catalog.fields).map(([key,s]) => [key,s.type==='checkbox' ? s.checked : s.value]))
const op = {id:'lamp', name:'Lámpara', function:'write_single_coil', address:7,count:1, ui:{description:'Activa el indicador.'}}
test('una selección se aplica una vez al dispositivo exacto y conserva la descripción y el resto del borrador', () => {
  const device=createDevice(), other=createDevice(2), draft={base:{},devices:[device,other]}
  const oldRead={id:'temp',name:'Lectura existente',function:'read_input_registers',address:5,count:1,type:'int16',scale:0.1,offset:0,unit:'°C'}
  device.operations=[importOperation('read',oldRead)]
  const snapshot=draftSnapshot(values,draft).identity
  const preview={draft_id:'draft',device_key:device.key,context_revision:'r1',selection_revision:'s1',additions:[{candidate_id:'x',kind:'write',operation:op}],skipped_existing:[],conflicts:[],issues:[],warnings:[],capacity_after:{}}
  const result=applyPreview(draft,values,snapshot,'draft',device.key,'r1',preview)
  assert.ok(result)
  assert.equal(result.devices[1],other)
  assert.deepEqual(deviceConfig(result.devices[0]).reads,[oldRead])
  assert.deepEqual(deviceConfig(result.devices[0]).writes,[op])
  assert.deepEqual(operationConfig(importOperation('write',op)),op)
  assert.equal(draft.devices[0].operations.length,1)
  assert.equal(applyPreview(result,values,snapshot,'draft',device.key,'r1',preview),null)
  assert.equal(applyPreview(draft,values,snapshot,'draft',other.key,'r1',preview),null)
  assert.equal(applyPreview(draft,values,snapshot,'draft',device.key,'r2',preview),null)
  assert.equal(applyPreview(draft,values,snapshot,'draft',device.key,'r1',{...preview,conflicts:['x']}),null)
})
test('la proyección de validación excluye credenciales y extensiones ajenas a Modbus',()=>{
  const device=createDevice(), draft={base:{},devices:[device]}
  const local={...values,'f-seckey':'confidential-only','f-apnpass':'confidential-only','f-location-source':'none'}
  const context=draftContext('d',device.key,'r',local,draft)
  assert.equal(JSON.stringify(context).includes('confidential-only'),false)
  assert.equal(context.devices[0].key,device.key)
  assert.equal(context.location_bytes,4)
  assert.equal(context.devices[0].read_mode,'grouped')
  assert.equal(context.devices[0].inter_read_ms,250)
  assert.ok(context.configuration_bytes>0)
})

test('el filtro existente cambia de presentación sin duplicar la escritura ni sustituir sus parámetros', () => {
  const config = JSON.parse(readFileSync(new URL('../../../../nodo/tests/fixtures/motion-controls.json',import.meta.url)))
  const filter = config.modbus.devices[0].writes.find(write => write.id === 'band')
  const device = createDevice()
  device.operations = [importOperation('write',{...filter, name:'Filtro local',ui:{kind:'number',step:1}})]
  const draft = {base:{},devices:[device]}
  const id = draftSnapshot(values,draft).identity
  const before = deviceConfig(device).writes[0]
  const change = {id:filter.id,candidate_id:'write-1',ui:filter.ui}
  const preview = {draft_id:'d',device_key:device.key,context_revision:'r',selection_revision:'s',
    conflicts:[],issues:[],skipped_existing:[],additions:[],updates:[change]}
  const apply = patch => applyPreview(draft, values, id, 'd', device.key, 'r', {...preview,...patch})
  const updated = apply({}).devices[0]
  assert.equal(updated.operations[0].key,device.operations[0].key)
  assert.deepEqual(deviceConfig(updated).writes,[{...before,ui:filter.ui}])
  assert.deepEqual(deviceConfig(device).writes,[before])
  assert.equal(apply({updates:[change,change]}),null)
  assert.equal(apply({updates:[{...change,id:'missing'}]}),null)
  assert.equal(apply({skipped_existing:['write-1']}),null)
  assert.equal(apply({updates:[]}),null)
  device.operations[0].values['operation-address']='55'
  assert.equal(apply({}),null)
})

test('la pausa de cero y el modo de lectura solo afectan al dispositivo elegido',()=>{
  const device=createDevice(), other=createDevice(2), draft={base:{},devices:[device,other]}
  const snapshot=draftSnapshot(values,draft).identity
  const apply=device_changes=>applyPreview(draft,values,snapshot,'d',device.key,'r',{
    draft_id:'d',device_key:device.key,context_revision:'r',selection_revision:'s',
    conflicts:[],issues:[],skipped_existing:[],additions:[],device_changes})
  const result=apply({inter_read_ms:0, read_mode:'individual'})
  assert.equal(result.devices[1],other)
  assert.equal(deviceConfig(result.devices[0]).inter_read_ms,0)
  assert.equal(deviceConfig(result.devices[0]).read_mode,'individual')
  assert.equal(deviceConfig(device).read_mode,'grouped')
  assert.equal(deviceConfig(device).inter_read_ms,250)
  for (const invalid of [{slave_id:3},{inter_read_ms:5001},{inter_read_ms:-1},{inter_read_ms:0.1},{read_mode:'invalid'}])
    assert.equal(apply(invalid),null)
})

test('se conserva la inversión de bits leídos sin asignar una conversión a las escrituras de bobinas',()=>{
  const bit = {name:'Alarma',id:'alarm',address:8,count:1,scale:-1,offset:1}
  for(const name of ['read_discrete_inputs','read_coils']){
    const raw = {...bit,function:name}
    assert.deepEqual(operationConfig(importOperation('read',raw)),raw)
  }
  const coil=operationConfig(importOperation('write',{...bit,function:'write_single_coil'}))
  assert.equal('scale' in coil || 'offset' in coil,false)
})

