import test from 'node:test'
import assert from 'node:assert/strict'
import { activationChoices, activationTarget, changeActivation, newActivationId, nodeOperationStatus } from '../src/lib/node-activation.ts'
import { scheduledMinute, schedulePending } from '../src/lib/update-schedule.ts'

test('el selector antepone una operación activa y espera una respuesta válida del nodo seleccionado', () => {
  const snapshot = { origin: 3, lectura: null, envio: null }
  const transfer = (state, age, active = false) => ({ state, hace_s: age, viva: active })
  assert.deepEqual(nodeOperationStatus(3, snapshot), { key: 'none', blocked: false })
  for (const data of [null, {}, { ...snapshot, origin: 8 }, { ...snapshot, envio: {} }, { ...snapshot, lectura: transfer('other', 2) }]) {
    assert.deepEqual(nodeOperationStatus(3, data), { key: 'unavailable', blocked: true })
  }
  const read = transfer('done', 5)
  for (const [phase, key] of [['pending', 'sending'], ['sending', 'sending'], ['committing', 'confirming']]) {
    const data = { ...snapshot, lectura: read, envio: transfer(phase, 40, true) }
    assert.deepEqual(nodeOperationStatus(3, data), { key, blocked: true })
  }
  const sent = transfer('done', 1)
  const data = { ...snapshot, lectura: transfer('reading', 2, true), envio: sent }
  assert.deepEqual(nodeOperationStatus(3, data), { key: 'reading', blocked: true })
  assert.deepEqual(nodeOperationStatus(3, { ...data, lectura: read }), { key: 'sendDone', blocked: false })
  assert.deepEqual(nodeOperationStatus(3, { ...data, lectura: transfer('failed', 0) }), { key: 'readFailed', blocked: false })
  assert.deepEqual(nodeOperationStatus(3, { ...data, lectura: transfer('cancelled', 0) }), { key: 'readCancelled', blocked: false })
})

const original = '001122334455'
const replacement = '112233445566'
const target = { node_id: 3, device_uid: original }
const retired = { ...target, name:'Huerto', can_reactivate:false }

test('la reutilización del número separa los equipos y bloquea la reactivación anterior', () => {
  const list = { inactive:[retired], pending:[] }
  const options = activationChoices([{value:'3',label:'Patio',uid:replacement}], list, 'De baja')
  assert.equal(options.length,2)
  assert.equal(activationTarget(options,list,'3').device_uid,replacement)
  const previous = activationTarget(options,list,options[1].value)
  assert.equal(previous.device_uid,original)
  assert.equal(previous.blocked,true)
  assert.equal(activationTarget([{value:'3',label:'Patio'}],list,'3'),null)
})

test('una respuesta de estado de otro equipo no permite enviar la baja', async t => {
  const calls = []
  t.mock.method(globalThis,'fetch',async (_path,opts)=>{
    calls.push(opts.method)
    return Response.json({node_id:3, device_uid:replacement, inactive:[]})
  })
  await assert.rejects(changeActivation({...target,active:false},newActivationId()),/node_activation_conflict/)
  assert.deepEqual(calls,[undefined])
})

test('si se interrumpe la confirmación se recupera la operación de la misma identidad', () => {
  const operation_id = newActivationId()
  const list = {inactive:[], pending:[{...target,active:false,operation_id}]}
  assert.equal(activationTarget([{value:'3',label:'Huerto',uid:original}],list,'3').operation_id,operation_id)
  assert.equal(activationTarget([{value:'3',label:'Huerto',uid:replacement}],list,'3'),null)
})

test('la cita exige un minuto local futuro que exista y distingue el vencimiento', () => {
  const old = process.env.TZ
  try {
    process.env.TZ = 'Europe/Madrid'
    assert.equal(scheduledMinute('2027-03-28','02:30',0),null)
    assert.equal(scheduledMinute('2027-02-29','12:00',0),null)
    const expected = Date.UTC(2027,0,15,13,35)
    assert.equal(scheduledMinute('2027-01-15','14:35',0),expected/1000)
    assert.equal(scheduledMinute('2027-01-15','14:35',expected),null)
    assert.equal(schedulePending({state:'scheduled'}), true)
    assert.equal(schedulePending({state:'missed'}), false)
  } finally { if (old === undefined) delete process.env.TZ; else process.env.TZ=old }
})
