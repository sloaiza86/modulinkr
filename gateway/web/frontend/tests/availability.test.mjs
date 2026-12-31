import assert from 'node:assert/strict'
import test from 'node:test'
import { availabilityPercentage } from '../src/lib/availability.ts'
import { getDemoGatewayAvailability } from '../src/lib/demo-metrics.ts'

const hourMs = 60 * 60 * 1000

test('se pondera el tiempo y se recortan ambos extremos a la ventana solicitada', () => {
  const intervals = [
    { startMs: -2 * hourMs, endMs: -hourMs, available: false },
    { startMs: -hourMs, endMs: 20 * hourMs, available: true },
    { startMs: 20 * hourMs, endMs: 21 * hourMs, available: false },
    { startMs: 21 * hourMs, endMs: 25 * hourMs, available: true },
  ]
  assert.equal(availabilityPercentage(intervals, 0, 24 * hourMs), 23 / 24 * 100)
  assert.equal(availabilityPercentage(intervals, -2 * hourMs, 25 * hourMs), 25 / 27 * 100)
  const reordered = [...intervals].reverse()
  const original = structuredClone(reordered)
  assert.equal(availabilityPercentage(reordered, 0, 24 * hourMs), 23 / 24 * 100)
  assert.deepEqual(reordered, original)
})

test('los datos contradictorios o inválidos quedan sin porcentaje', () => {
  for (const intervals of [
    [{ startMs: 0, endMs: 60, available: true }, { startMs: 50, endMs: 100, available: false }],
    [{ startMs: NaN, endMs: 100, available: true }],
  ]) assert.equal(availabilityPercentage(intervals, 0, 100), null)
  assert.equal(availabilityPercentage([], 0, 0), null)
  assert.equal(availabilityPercentage([], 100, 0), null)
  assert.equal(availabilityPercentage([], 0, Infinity), null)
})

test('cero y cien son resultados válidos cuando existe observación de toda la ventana', () => {
  assert.equal(availabilityPercentage([{ startMs: 0, endMs: 100, available: false }], 0, 100), 0)
  assert.equal(availabilityPercentage([{ startMs: 0, endMs: 100, available: true }], 0, 100), 100)
})

test('las muestras calculan 24 horas y excluyen la caída anterior a esa ventana', () => {
  for (const [varied, outageSeconds] of [[false, 180], [true, 75]]) {
    const sample = getDemoGatewayAvailability(varied)
    assert.equal(sample.windowHours, 24)
    assert.equal(sample.endMs - sample.startMs, 24 * hourMs)
    const expected = (24 * hourMs - outageSeconds * 1000) / (24 * hourMs) * 100
    assert.equal(sample.percentage, expected)
    assert.equal(sample.percentage, availabilityPercentage(sample.intervals, sample.startMs, sample.endMs))
    assert.notEqual(sample.percentage, availabilityPercentage(sample.intervals, sample.intervals[0].startMs, sample.endMs))
  }
})

test('los intervalos sin información cuentan como no disponibles en toda la ventana', () => {
  assert.equal(availabilityPercentage([], 0, 100), 0)
  assert.equal(availabilityPercentage([{ startMs: 20, endMs: 80, available: true }], 0, 100), 60)
  assert.equal(availabilityPercentage([{ startMs: 0, endMs: 100, available: null }], 0, 100), 0)
  assert.equal(availabilityPercentage([{ startMs: 0, endMs: 40, available: true }, { startMs: 60, endMs: 100, available: true }], 0, 100), 80)
})
