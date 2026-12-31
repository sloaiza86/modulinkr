import assert from 'node:assert/strict'
import test from 'node:test'
import { getDemoNodeReadings, readingAvailability } from '../src/lib/demo-metrics.ts'

test('el recuento sigue la colección al añadir o retirar medidas', () => {
  const readings = getDemoNodeReadings('supernode')
  assert.deepEqual(readingAvailability(readings), { available: readings.length, total: readings.length })
  const extended = [...readings, { points: [{ hour: 0, value: 0 }] }, { points: [{ hour: 0, value: null }] }]
  assert.deepEqual(readingAvailability(extended), { available: readings.length + 1, total: readings.length + 2 })
  assert.deepEqual(readingAvailability([]), { available: 0, total: 0 })
})

test('la prueba parcial conserva el histórico y no contamina las lecturas disponibles', () => {
  const healthy = getDemoNodeReadings('node')
  const partial = getDemoNodeReadings('node', true)
  assert.deepEqual(readingAvailability(partial), { available: healthy.length - 1, total: healthy.length })
  for (const reading of partial) {
    assert.equal(reading.points.length, 25)
    assert.equal(reading.points[0].hour, -24)
    assert.equal(reading.points.at(-1).hour, 0)
  }
  assert.equal(partial.find((reading) => reading.id === 'humidity').points.at(-1).value, null)
  assert.deepEqual(readingAvailability(healthy), { available: healthy.length, total: healthy.length })
})

test('un dato anterior no sustituye una lectura actual ausente o no finita', () => {
  const readings = [null, undefined, NaN, Infinity].map((value) => ({ points: [{ hour: -1, value: 25 }, { hour: 0, value }] }))
  readings.push({ points: [] })
  assert.deepEqual(readingAvailability(readings), { available: 0, total: readings.length })
})
