import assert from 'node:assert/strict'
import test from 'node:test'
import { configurationHistory, configurationNotice, operationText, transferTitle } from '../src/lib/node-operations.ts'
import { pollJob, queueConfiguration } from '../src/lib/settings-api.ts'
import { UsbConfig } from '../src/lib/usb-config.ts'

test('el resultado, el historial y la campana mantienen la vía y la causa sin mostrar diagnósticos', () => {
  for (const [transport, name] of [['lora', 'LoRa'], ['nbiot', 'NB-IoT']]) {
    const job = { transport, outcome: 'rejected', code: 'usb_config_backup_pending', detail: 'diagnostic' }
    const result = operationText(job, false)
    const notification = configurationNotice(['configuration', 7, 'write', 92, transport, job.outcome, job.code].join('.'))
    assert.equal(notification.message, result.message)
    assert.equal(notification.destination, 'node:7:summary:write:92')
    assert.equal(configurationHistory('node.config.state', { state: 'failed', transport, operation_id: 92, reason: job.code }),
      result.message + ' · Operación 92')
    assert.ok(result.heading.includes(name))
    assert.ok(result.action.includes('USB'))
    assert.ok(!result.message.includes('diagnostic'))
    assert.ok(transferTitle(true, transport).endsWith(name))
    assert.ok(transferTitle(false, transport).endsWith(name))
  }
  assert.doesNotMatch(transferTitle(true), /LoRa|NB-IoT/)
  assert.doesNotMatch(operationText({outcome:'unconfirmed'}, false).message, /rechazó/)
})

test('una respuesta perdida conserva la misma solicitud y consulta el mismo resultado', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    calls.push([path, options.body])
    if (calls.length % 2) throw new TypeError('offline')
    return Response.json({ id: 8, transport: 'nbiot', state: 'done', outcome: 'applied' })
  })
  const signal = new AbortController().signal
  const job = await queueConfiguration('/api/config/mesh/enviar', {origin:7}, signal)
  const result = await pollJob('/api/config/lora/estado', job.id, signal, () => {})
  assert.equal(result.outcome, 'applied')
  assert.deepEqual(calls[0], calls[1])
  assert.match(JSON.parse(calls[0][1]).request_id, /^[0-9a-f]{32}$/)
  assert.deepEqual(calls[2], ['/api/config/lora/estado?id=8', undefined])
  assert.deepEqual(calls[2], calls[3])
})

test('una entrega sin confirmación y un rechazo tienen resultados distintos', async t => {
  const state = { id: 7, state: 'done', transport: 'lora', outcome: 'unconfirmed' }
  t.mock.method(globalThis, 'fetch', async () => Response.json(state))
  const poll = () => pollJob('/api/config/lora/estado', 7, new AbortController().signal, () => {})
  await assert.rejects(poll(), /Sin confirmar/)
  Object.assign(state, {state:'failed', outcome:'rejected', code:'usb_config_backup_pending'})
  await assert.rejects(poll(), /rechazó.*USB/)
})

test('un acuse USB perdido repite la confirmación y nunca repite la escritura', async t => {
  const session = new UsbConfig({})
  const identity = {device_uid:'aaaaaaaaaaaa', usb_config_backup_ack:1}
  const receipt = {...identity,origin:7,operation_id:'b'.repeat(32),config_hash:'c'.repeat(64),state:'confirmed'}
  const commands = []
  session.isOpen = () => true
  session.hello = async () => identity
  session.send = async command => { commands.push(command) }
  session.waitLine = async () => {
    if (commands.length === 1) throw new Error('offline')
    return 'CFG:CONFIG.BACKUP.ACK.OK'
  }
  let operation = receipt.operation_id
  t.mock.method(globalThis,'fetch',async path => path === '/auth/session'
    ? Response.json({csrf_token:'fixture'}) : Response.json({state:'queued',operation_id:operation}))
  await session.confirmBackup(identity,{receipt,readback:'{}'})
  assert.deepEqual(commands, Array(2).fill('CFG.CONFIG.BACKUP.ACK ' + receipt.operation_id + ' ' + receipt.config_hash))
  operation = 'a'.repeat(32)
  await assert.rejects(session.confirmBackup(identity,{receipt,readback:'{}'}), /Falta confirmar/)
  assert.equal(commands.length,2)
})
