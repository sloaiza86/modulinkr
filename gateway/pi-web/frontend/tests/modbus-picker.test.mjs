import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { nodeKey, pickerItems, previewGuided, registerWords } from '../src/lib/modbus-picker.ts'
import { catalogAction } from '../src/lib/control-api.ts'
import { RawValidationError } from '../src/lib/modbus-raw.ts'
import { languages } from '../src/lib/locale.ts'

const register = { id: 'correction', device: 0, name: 'Corrección', function: 'write_single_register', type: 'int16', address: 259, count: 1, scale: Math.fround(0.1), offset: 0, ui: { min: -10, max: 10, step: 0.1 } }
const wide = { ...register, function: 'write_multiple_registers', count: 2, type: 'uint32', scale: 1, ui: {}, byte_order: 'ABCD' }
const convert = (entry, value) => registerWords(catalogAction(entry), value)

test('catalog reads retain slave, zero-based address, count and CRC', () => {
  const reads = [1, 2, 3, 4].map(fn => ({ id: 'reading', name: 'Energía', unit: 'kWh', function: fn, address: 120, count: fn < 3 ? 1 : 2 }))
  const options = pickerItems({ reads, writes: [register] }, false)
  assert.deepEqual(options.map(option => option.fn), [1, 2, 3, 4])
  const { address, count, fn } = options[2]
  assert.equal(previewGuided({ slave: '05', address: String(address), count: String(count), fn, words: '0' }).frame, '05 03 00 78 00 02 45 96')
  assert.deepEqual(pickerItems({ reads, writes: [] }, true), [])
  assert.deepEqual(pickerItems(undefined, false), [])
})

test('FC06 converts a signed physical value without truncation, including the float32 catalog scale', () => {
  const [option] = pickerItems({ writes: [register] }, true)
  const words = registerWords(option.action, -0.5)
  assert.equal(words, '65531')
  assert.equal(previewGuided({ slave: '5', address: '259', count: '1', fn: option.fn, words }).frame, '05 06 01 03 FF FB 79 C1')
  for (const invalid of [-10.1, 10.1, 0.01, Infinity, null, '', true]) assert.throws(() => registerWords(option.action, invalid), RawValidationError)
  assert.equal(convert({ ...register, type: 'uint16', offset: 1 }, 1.5), '5')
  assert.throws(() => convert({ ...register, type: 'uint16' }, -1))
  assert.throws(() => convert({ ...register, scale: 0 }, 1))
})

test('FC10 preserves all byte orders, signed values, offsets and IEEE 754', () => {
  for (const [byte_order, words] of Object.entries({ ABCD: '258 772', BADC: '513 1027', CDAB: '772 258', DCBA: '1027 513' })) {
    assert.equal(convert({ ...wide, byte_order }, 0x01020304), words)
  }
  assert.equal(convert({ ...wide, type: 'int32' }, -2147483648), '32768 0')
  assert.equal(convert({ ...wide, type: 'float32', scale: 2, offset: 1 }, 4), '16320 0')
  assert.equal(convert({ ...wide, type: 'float32', byte_order: 'CDAB' }, -1.5), '0 49088')
  assert.equal(convert(wide, 4294967295), '65535 65535')
  for (const invalid of [4294967296, -1, 0.5]) assert.throws(() => convert(wide, invalid))
  assert.throws(() => convert({ ...wide, type: 'float32' }, 1e100))
  assert.throws(() => convert({ ...wide, byte_order: '' }, 1))
})

test('FC05 and FC0F require each coil to be chosen explicitly and pack low bits first', () => {
  const coil = { ...register, function: 'write_single_coil', ui: {}, type: null }
  assert.equal(convert(coil, true), '1')
  assert.equal(convert(coil, [false]), '0')
  assert.throws(() => convert(coil, 1))
  const group = { ...coil, count: 9, function: 'write_multiple_coils' }
  assert.throws(() => convert(group, [true, null]))
  const words = convert(group, [true, false, false, false, true, false, false, true, true])
  const preview = previewGuided({ slave: '0x05', address: '0x103', count: '9', fn: 15, words })
  assert.equal(preview.values.slave, '5')
  assert.match(preview.frame, /^05 0F 01 03 00 09 02 91 01 /)
})

test('select and fixed actions accept only catalog values', () => {
  const fixed = { ...register, ui: { kind: 'action', value: 0.5 } }
  assert.equal(convert(fixed, 0.5), '5')
  assert.throws(() => convert(fixed, 0.4))
  const select = { ...register, ui: { kind: 'select', options: [{ label: 'A', value: 1 }, { label: 'B', value: 2 }] } }
  assert.equal(convert(select, 2), '20')
  assert.throws(() => convert(select, 3))
})

test('direct frames and node identity changes fail closed', () => {
  const base = { node_id: 7, device_uid: '010203040506', signature: 42, catalog_revision: 'a' }
  for (const change of [{ node_id: 8 }, { device_uid: '010203040507' }, { signature: 43 }, { catalog_revision: 'b' }]) {
    assert.notEqual(nodeKey(base), nodeKey({ ...base, ...change }))
  }
  const draft = { slave: '1', fn: 16, address: '0', count: '2', words: '1 2' }
  for (const change of [{ slave: '0' }, { address: '65535' }, { words: '2' }, { words: '-5 2' }, { fn: 17 }]) {
    assert.throws(() => previewGuided({ ...draft, ...change }), RawValidationError)
  }
})

test('all seven picker catalogs have the same keys and placeholders', () => {
  const localized = lang => JSON.parse(readFileSync(new URL('../src/locales/modbus-picker.' + lang + '.json', import.meta.url), 'utf8'))
  const reference = localized('es')
  for (const lang of languages) {
    const labels = localized(lang)
    assert.deepEqual(Object.keys(labels), Object.keys(reference))
    for (const [field, text] of Object.entries(labels)) {
      assert.ok(text.trim().length, lang + '.' + field)
      assert.deepEqual((text.match(/\{[a-z]+\}/g) ?? []).sort(), (reference[field].match(/\{[a-z]+\}/g) ?? []).sort())
    }
  }
})
