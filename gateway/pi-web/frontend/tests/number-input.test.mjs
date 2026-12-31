import assert from 'node:assert/strict'
import test from 'node:test'
import { parseNumeric, stepNumeric } from '../src/lib/number-input.ts'

test('la entrada inválida no se convierte en otro número al eliminar caracteres', () => {
  for (const value of ['', ' ', '-', '+', '.', '1e', '12abc', '1.2.3', '1,2,3', '--1', 'Infinity', 'NaN']) assert.equal(parseNumeric(value), null, value)
  assert.equal(parseNumeric('0'), 0)
  assert.equal(parseNumeric('-3'), -3)
  assert.equal(parseNumeric('0,5'), 0.5)
  assert.equal(parseNumeric('1e-3'), 0.001)
})

test('los incrementos decimales no introducen residuos de coma flotante', () => {
  assert.equal(stepNumeric('0.1', 1, 0.2), '0.3')
  assert.equal(stepNumeric('-3', 1, 0.5), '-2.5')
  assert.equal(stepNumeric('0.0000001', 1, 1e-7), '2e-7')
  assert.equal(stepNumeric('1.5', -1, 0.5), '1')
  assert.equal(stepNumeric('0', 1, 1e-20), '1e-20')
  assert.equal(stepNumeric('0', 1, 1e-101), '1e-101')
})

test('las flechas respetan los límites y conservan el cero como valor válido', () => {
  assert.equal(stepNumeric('9.5', 1, 1, 0, 10), '10')
  assert.equal(stepNumeric('0.5', -1, 1, 0, 10), '0')
  assert.equal(stepNumeric('0', -1, 1, 0, 10), '0')
  assert.equal(stepNumeric('', 1, 0.5, 2, 10), '2')
})

test('un incremento no finito no introduce Infinity en el borrador', () => {
  assert.equal(stepNumeric('1e308', 1, 1e308), '1e308')
})

test('la reserva numérica depende del rango y precisión declarados', async () => {
  const { numericWidthSamples } = await import('../src/lib/number-input.ts')
  assert.deepEqual(numericWidthSamples('0', -10, 10, 0.1), ['0','-10.0','10.0'])
  assert.deepEqual(numericWidthSamples('25'), ['25'])
  assert.deepEqual(numericWidthSamples('', 0, 100, 1e-3), ['0','0.000','100.000'])
})
