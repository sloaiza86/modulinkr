import test from 'node:test'
import assert from 'node:assert/strict'
import { emptyNodeValues, nodeValues, occupiedNodeId } from '../src/lib/node-drafts.ts'

test('el alta vacía conserva predeterminados y red, sin copiar identidad ni dispositivos de edición', () => {
  const edited = {'f-id':'7','f-name':'Nodo editado','f-desc':'Descripción','f-freq':'869525000','f-mbroker':'broker.example','radio-puertos':'/dev/ttyUSB0'}
  const blank = emptyNodeValues({'f-id':'1','f-name':'Ejemplo','f-type':'node','f-baud':'9600'},edited)
  assert.equal(blank['f-id'],''); assert.equal(blank['f-name'],''); assert.equal(blank['f-desc'],'')
  assert.equal(blank['f-baud'],'9600'); assert.equal(blank['f-freq'],'869525000'); assert.equal(blank['f-mbroker'],'broker.example')
  assert.equal(blank['radio-puertos'],undefined)
  blank['f-name']='Alta propia'; assert.equal(edited['f-name'],'Nodo editado')
  assert.deepEqual(nodeValues({'f-id':'7','api-url':'https://example.test'}),{'f-id':'7'})
})
test('el ID ocupado se bloquea para alta y para otro nodo, permitiendo la identidad propia en edición', () => {
  assert.equal(occupiedNodeId('7',['7','23']),true)
  assert.equal(occupiedNodeId('7',['7','23'],7),false)
  assert.equal(occupiedNodeId('23',['7','23'],7),true)
  assert.equal(occupiedNodeId('8',['7','23']),false)
})
