import assert from 'node:assert/strict'
import test from 'node:test'
import { validUnitLabel, displayUnit } from '../src/lib/catalog-presentation.ts'

test('las unidades son etiquetas UTF-8 de hasta ocho bytes', () => {
  for (const unit of ['', '°C', '% HR', 'Hz', 'm/s²', 'µµµµ', '12345678']) assert.equal(validUnitLabel(unit), true, unit)
  for (const unit of ['µµµµµ', '123456789', 'bad\nunit', '\u0000', '\ud800']) assert.equal(validUnitLabel(unit), false, unit)
})
test('se conserva la presentación de las unidades del histórico existente', () => {
  assert.equal(displayUnit('C'), '°C')
  assert.equal(displayUnit('%RH'), '% HR')
  assert.equal(displayUnit('°C'), '°C')
  assert.equal(displayUnit('m/s²'), 'm/s²')
})
