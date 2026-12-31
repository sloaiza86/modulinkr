import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {canReview, editedControl, emptyChoices, previewChanges, rememberChoices, restoreChoices, toggleEntry} from '../src/review/modbus-catalog.ts'
import {importOperation} from '../src/review/settings-model.ts'
import {catalogAction} from '../src/lib/control-api.ts'

const key='write-1'
const write={kind:'write',id:'band',key,function:'write_single_register',address:31,count:1,scale:1,offset:0}
const target={slave_id:1,read_mode:'grouped',inter_read_ms:250,writes:[write]}
const device={read_mode:'individual',inter_read_ms:0,evidence:[{source:'doc',location:'1'}]}
const catalog={device,revision:1,entries:[write,{kind:'read',id:'result',key:'read-0',address:7}]}
const choices={...toggleEntry(emptyChoices(),key,true),controls:{[key]:{kind:'action',value:1}},device_fields:['inter_read_ms']}

test('la presentación de una escritura existente requiere una elección explícita',()=>{
  const ordinary=toggleEntry(emptyChoices(),key,false)
  assert.deepEqual(ordinary.update_presentations,[])
  assert.deepEqual(restoreChoices([key],catalog,target),ordinary)
  assert.deepEqual(choices.update_presentations,[key])
  assert.deepEqual(previewChanges(choices,[]).controls,choices.controls)
  const removed=toggleEntry(choices,key,true)
  assert.deepEqual(removed.update_presentations,[])
  assert.deepEqual(removed.selected,[])
  assert.deepEqual(previewChanges(removed,[]).controls,{})
  assert.deepEqual(previewChanges(removed,[key]).controls,choices.controls)
})

test('una revisión fallida o ajena conserva los ajustes. Un cambio de registro invalida la sustitución',()=>{
  const stored=JSON.parse(JSON.stringify(rememberChoices(choices,catalog,target)))
  const revised={...catalog,revision:2}
  assert.deepEqual(restoreChoices(stored,revised,target),choices)
  assert.deepEqual(restoreChoices(stored,{...revised,entries:[write,{...catalog.entries[1],address:9}]},target),choices)
  const ordinary=toggleEntry(emptyChoices(),key,false)
  assert.deepEqual(restoreChoices(rememberChoices(ordinary,catalog,target),
    {...revised,entries:[{...write,description:'Corregida'}]},target),ordinary)
  const moved=restoreChoices(stored,revised,{...target,writes:[{...write,address:10}]})
  assert.deepEqual(moved.selected,[])
  assert.deepEqual(moved.update_presentations,[])
  assert.deepEqual(restoreChoices(stored,revised,{...target,slave_id:2}),emptyChoices())
  const updated=restoreChoices(stored,{...revised,entries:[{...write,scale:0.1}]},target)
  assert.deepEqual(updated.controls,{})
  assert.deepEqual(updated.update_presentations,[])
})

test('es posible revisar cambios de presentación o de dispositivo sin añadir operaciones',()=>{
  const base={additions:[],issues:[],conflicts:[],skipped_existing:[]}
  assert.equal(canReview(base),false)
  assert.equal(canReview({...base,updates:[{id:'band'}]}),true)
  assert.equal(canReview({...base,device_changes:{inter_read_ms:0}}),true)
  for(const field of ['issues','conflicts','skipped_existing']) assert.equal(canReview({...base,updates:[{}],[field]:[key]}),false)
})

test('se aplica el tipo efectivo y se eliminan campos ajenos al control elegido',()=>{
  const row=importOperation('write',{...write,ui:{kind:'number',step:2,read_ids:['result'],advanced:true}})
  row.values['operation-kind']='auto'
  assert.deepEqual(editedControl(row,false),{kind:'number',step:2,advanced:true})
  row.values['operation-kind']='action'
  row.values['operation-value']='0'
  const ui=editedControl(row,true)
  assert.deepEqual(ui,{kind:'action',value:0,advanced:true,read_ids:['result']})
  assert.equal(catalogAction({...write,device:0,ui}).confirm,true)
  row.values['operation-confirm']='no'
  assert.equal(editedControl(row,true).confirm,false)
  row.values['operation-kind']='select'
  row.options=[{label:'Cero',value:0,input:'0'}]
  assert.deepEqual(editedControl(row,false).options,[{label:'Cero',value:0}])
  const bits=importOperation('write',{...write,function:'write_multiple_coils',count:2,ui:{labels:['Luz','Motor']}})
  assert.deepEqual(editedControl(bits,false),{kind:'switch',labels:['Luz','Motor']})
})

test('los siete idiomas incluyen los textos de selección, revisión y validación',()=>{
  for(const locale of ['es','ca','ca-valencia','en','eu','gl','oc-aranes']){
    const file=locale==='es'?'review/modbus-catalog.es.json':'locales/workspace/'+locale+'.json'
    const raw=readFileSync(new URL('../src/'+file,import.meta.url),'utf8')
    const json=JSON.parse(raw)
    const copy=json['modbus-catalog']??json
    for(const key of ['updateOnly','before','after','adjust','previewOnly','noConfirmation','addFeedback','applyChanges','savedChanges','invalid_step','unrepresentable_value']){
      assert.ok(copy[key]||copy.issues[key],locale+' '+key)
      assert.equal(raw.split('"'+key+'":').length,2,locale+' '+key)
    }
  }
})
