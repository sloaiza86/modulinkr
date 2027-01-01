import test from 'node:test'
import assert from 'node:assert/strict'
import { assertModbusConsoleLayout } from './browser/modbus-console-layout.contract.mjs'

function sample(fn = 3) {
  const box = (x, y, width, height) => ({ x, y, width, height })
  return {
    fn, gap: 24, overflow: false,
    sections: [box(0, 0, 1000, 200), box(0, 224, 1000, 300), box(0, 548, 1000, 200)],
    controls: {
      function: box(16, 64, 968, 32), address: box(16, 144, 309, 32),
      count: { ...box(345, 144, 309, 32), disabled: fn === 5 || fn === 6, value: fn === 5 || fn === 6 ? '1' : '3' },
      values: { ...box(674, 144, 310, 32), disabled: fn < 5 },
    },
  }
}

test('all guided functions keep the same controls and expected availability', () => {
  for (const fn of [1, 2, 3, 4, 5, 6, 15, 16]) assert.equal(assertModbusConsoleLayout(sample(fn), sample()).passed, true)
})
test('the previous asymmetric row and an additional empty gap fail the contract', () => {
  const previous = sample()
  previous.sections[0].width = 325
  assert.throws(() => assertModbusConsoleLayout(previous), /edges/)
  const extra = sample()
  extra.sections[2].y += 30
  assert.throws(() => assertModbusConsoleLayout(extra), /gap/)
})
test('a removed or shifted value field and an enabled reading value fail the contract', () => {
  const missing = sample()
  delete missing.controls.values
  assert.throws(() => assertModbusConsoleLayout(missing), /Missing permanent/)
  const shifted = sample(6)
  shifted.controls.values.y += 50
  assert.throws(() => assertModbusConsoleLayout(shifted, sample()), /control moved/)
  const editable = sample()
  editable.controls.values.disabled = false
  assert.throws(() => assertModbusConsoleLayout(editable), /availability/)
})
test('visible errors may grow downward while section gaps and control presence remain intact', () => {
  const error = sample(16)
  error.controls.values.y += 40
  error.sections[1].height += 40
  error.sections[2].y += 40
  assert.equal(assertModbusConsoleLayout(error, sample(), { allowVerticalGrowth: true }).passed, true)
  const quantity = sample(6)
  quantity.controls.count.value = '3'
  assert.throws(() => assertModbusConsoleLayout(quantity), /fixed at one/)
})

test('a browser resize cannot be mistaken for a displaced form control', () => {
  const before = sample(), after = sample()
  before.viewport = { width: 390, height: 844, font: '16px' }
  after.viewport = { width: 354, height: 767, font: '16px' }
  assert.throws(() => assertModbusConsoleLayout(after, before), /viewport changed/)
})
