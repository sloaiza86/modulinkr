import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { languages, loadWorkspaceLocale, workspaceCatalog } from '../src/lib/locale.ts'
import { configurationBytes } from '../src/lib/node-configuration.ts'
import catalog from '../src/review/admin-fields.catalog.ts'
import { deviceErrors, nodeDraftErrors, nodeFieldErrors } from '../src/review/node-validation.ts'
import { buildNodeExample, createDevice, createOperation, importNodeExample } from '../src/review/settings-model.ts'
import { applyPreview, draftContext, draftSnapshot } from '../src/review/modbus-assistant-model.ts'

const seed = Object.fromEntries(Object.entries(catalog.fields)
  .map(([key, spec]) => [key, spec.type === 'checkbox' ? spec.checked : spec.value]))

test('el nombre de ejemplo cabe en el dispositivo y el aviso USB está disponible en los siete idiomas', async () => {
  const load = name => JSON.parse(readFileSync(new URL('../src/review/' + name + '.es.json', import.meta.url)))
  for (const language of languages) {
    await loadWorkspaceLocale(language)
    const name = workspaceCatalog('admin-copy', load('admin-copy')).previewData.environmentalSensor
    assert.ok(Buffer.byteLength(name) <= 16, language)
    assert.ok(workspaceCatalog('modbus-assistant', load('modbus-assistant')).errors.usb_only.includes('USB'))
  }
  await loadWorkspaceLocale('es')
})

test('las dos vías comprueban el JSON final, incluida la identidad y los metadatos', () => {
  const device = createDevice()
  const draft = {base: {node: {device_uid: 'aabbccddeeff'}}, devices: [device]}
  const preview = {draft_id:'d', device_key:device.key, context_revision:'r', skipped_existing:[],
    conflicts:[], issues:[], additions:[], device_changes:{inter_read_ms:251}}
  for (const [source, transport, limit] of [['local', 'usb', 16384], ['lora', 'mesh', 4096]]) {
    for (const excess of [0, 1]) {
      const values = {...seed, 'f-fuente':source, 'f-sec':true, 'f-seckey':'a5'.repeat(16), 'f-desc':'á'}
      const context = () => draftContext('d', device.key, 'r', values, draft)
      values['f-desc'] += 'x'.repeat(limit - context().configuration_bytes + excess)
      const {config, identity} = draftSnapshot(values, draft)
      const expected = structuredClone(config)
      expected.node.deployment_id = '001122334455'
      if (transport === 'mesh') delete expected.transport.lora.security.key
      assert.equal(Buffer.byteLength(JSON.stringify(expected)), limit + excess)
      assert.equal(context().transport, transport)
      assert.equal(context().configuration_bytes, limit + excess)
      assert.equal(!!nodeDraftErrors(values, [device], config).configuration, !!excess)
      assert.equal(!!applyPreview(draft, values, identity, 'd', device.key, 'r', preview), !excess)
      const loaded = importNodeExample(expected)
      const restored = buildNodeExample(loaded.values, loaded.devices, loaded.base)
      assert.deepEqual(restored, expected)
      assert.equal(configurationBytes(restored, transport), limit + excess)
    }
  }
})

test('la importación no convierte texto en booleano ni sustituye una dirección ausente por cero', () => {
  const device = createDevice()
  device.operations.push(createOperation('read'))
  for (const change of [
    config => {config.transport.lora.ack_enabled = 'false'},
    config => {config.transport.lora.sf = '7'},
    config => {delete config.modbus.devices[0].reads[0].address},
    config => {config.modbus.devices[0].inter_read_ms = false},
  ]) {
    const config = buildNodeExample(seed, [device])
    change(config)
    assert.throws(() => importNodeExample(config))
  }
})

test('los campos de red y custodia conservan sus límites antes de convertirlos', () => {
  for (const [field, valid, invalid] of [
    ['f-sf', ['7','12'], ['263','7.1']], ['f-bw',['125','250','500'],['65661']],
    ['f-relayqueue',['1','128'],['0','129','1.5']], ['f-missed',['1','255'],['0','256']],
    ['f-interval',['100','4294967295'],['99','4294967296']],
  ]) {
    for (const value of valid) assert.deepEqual(nodeFieldErrors({[field]:value}, [field]), {})
    for (const value of [...invalid, '']) assert.ok(nodeFieldErrors({[field]:value}, [field])[field])
  }
})

test('solo las escrituras exigen un identificador compatible con la orden Modbus', () => {
  const device = createDevice(), read = createOperation('read'), write = createOperation('write')
  device.operations = [read, write]
  read.values['operation-id'] = 'r'
  for (const id of ['w', 'W0', 'wa-', 'wa\n', '_0', 'w_123456']) {
    write.values['operation-id'] = id
    assert.equal(!!deviceErrors([device])['operation-id'], !['_0', 'w_123456'].includes(id), id)
  }
})

test('el editor comprueba las direcciones, pausas, tamaños e identificadores de todos los dispositivos', () => {
  const device = createDevice(), second = createDevice(2)
  const op = createOperation('read')
  device.operations = [op]
  const check = () => deviceErrors([device, second])
  for (const [values, field, valid, invalid] of [
    [device.values, 'device-name', 'é'.repeat(8), 'é'.repeat(8) + 'a'],
    [device.values, 'device-pause', '5000', '5001'], [device.values, 'device-address', '247', '2'],
    [op.values, 'operation-address', '65535', '65536'], [op.values, 'operation-count', '1', '2'],
  ]) {
    for (const bad of [invalid, '']) {
      values[field] = bad
      assert.ok(Object.keys(check()).length)
    }
    values[field] = valid
    assert.deepEqual(check(), {})
  }
  second.operations = Array.from({length: 8}, (_, i) => {
    const next = createOperation('read')
    next.values['operation-id'] = 'id' + i
    return next
  })
  assert.ok(check().devices)
  second.operations.pop()
  assert.deepEqual(check(), {})
  second.operations[0].values['operation-id'] = 'temp'
  assert.ok(check().devices)
})
