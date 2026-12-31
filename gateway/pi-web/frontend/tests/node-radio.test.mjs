import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { languages } from '../src/lib/locale.ts'
import { nodeBaseVariants, radioIssue, requireNodeRadio } from '../src/lib/node-radio.ts'
import copy from '../src/locales/node-radio.catalog.ts'

const deviceUid = '010203040506'
const selected = { region: 'EU868', deviceUid, variant: 'A152-EU868', antenna: true }

test('la referencia de la base y la antena corresponden al equipo y al perfil del Gateway', () => {
  for (const [region, base] of Object.entries(nodeBaseVariants)) {
    for (const variant of Object.values(nodeBaseVariants)) {
      const current = { ...selected, region, variant }
      assert.equal(radioIssue(current, deviceUid, region), base === variant ? null : 'radio_variant_incompatible')
    }
    assert.equal(radioIssue({ ...selected, region, variant: base, antenna: false }, deviceUid, region), 'radio_antenna_unconfirmed')
  }
  assert.equal(nodeBaseVariants.AS923, 'AS923')
  assert.equal(radioIssue(selected, deviceUid, 'CN470'), 'radio_variant_unconfirmed')
  assert.equal(radioIssue(selected, '010203040507', 'EU868'), 'radio_variant_unconfirmed')
  assert.equal(radioIssue(null, deviceUid, 'EU868'), 'radio_variant_unconfirmed')
  assert.equal(radioIssue({...selected, region: 'unknown'}, deviceUid, 'unknown'), 'radio_variant_incompatible')
})

test('los rechazos quedan registrados sin el borrador ni sus credenciales y permiten corregir la selección', async t => {
  const logged = []
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/api/logs/usb')
    logged.push(JSON.parse(options.body))
    return Response.json({state:'recorded'})
  })
  for (const [choice, reason] of [[null, 'radio_variant_unconfirmed'], [{...selected, antenna:false}, 'radio_antenna_unconfirmed'],
    [{ ...selected, variant:'A152-CN470', extra:'private' }, 'radio_variant_incompatible']]) {
    await assert.rejects(requireNodeRadio(choice, deviceUid, 'EU868', 4), {message:copy.errors[reason]})
    assert.deepEqual(logged.at(-1), {request_id:logged.at(-1).request_id, origin:4, device_uid:deviceUid,
      code:'node.config.usb.failed',data:{state:reason,kind:'node'}})
  }
  await requireNodeRadio(selected, deviceUid, 'EU868', 4)
  assert.equal(logged.length, 3)
})

test('si falla el registro se impide el envío y se informa del fallo', async t => {
  const operations = new Set()
  t.mock.method(globalThis, 'fetch', async (_path, options) => {
    operations.add(JSON.parse(options.body).request_id)
    return Response.json({}, {status:503})
  })
  await assert.rejects(requireNodeRadio(null, deviceUid, 'EU868', 4), {message:copy.errors.radio_variant_unconfirmed + ' ' + copy.logFailed})
  assert.equal(operations.size, 1)
})

test('las siete traducciones mantienen la región sin inventar una referencia AS923', () => {
  for (const locale of languages) {
    const labels = JSON.parse(readFileSync(new URL('../src/locales/node-radio.' + locale + '.json', import.meta.url)))
    assert.deepEqual(Object.keys(labels), Object.keys(copy))
    assert.deepEqual(Object.keys(labels.errors), Object.keys(copy.errors))
    assert.match(labels.antenna, /\{region\}/)
    assert.match(labels.as923, /AS923/)
    assert.doesNotMatch(labels.as923, /A152/)
  }
})
