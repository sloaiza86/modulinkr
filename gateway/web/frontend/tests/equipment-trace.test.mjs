import assert from 'node:assert/strict'
import test from 'node:test'
import { equipmentPercentAxis, equipmentTrace } from '../src/lib/equipment-trace.ts'

const series = values => values.map((value, timestamp) => ({ timestamp, value }))

test('las dos escalas conservan los extremos y sus horas, los cortes y el último valor', () => {
  const data = series(Array(2000).fill(22))
  data[317].value = 97
  data[1198].value = 4
  for (let i = 500; i < 794; i++) data[i].value = i === 638 ? 61 : null
  const original = structuredClone(data)
  for (const width of [200, 320, 740]) {
    const card = equipmentTrace(data, width, true, false)
    const expanded = equipmentTrace(data, width, false, false)
    assert.ok(expanded.length > card.length)
    for (const trace of [card, expanded]) {
      assert.ok(trace.every(point => point === data[point.timestamp]))
      assert.deepEqual(trace.filter(p => p.value && p.value !== 22), [data[317], data[638], data[1198]])
      const i = trace.indexOf(data[638])
      assert.equal(trace[i-1].value, null)
      assert.equal(trace[i+1].value, null)
      assert.equal(trace.at(-1), data.at(-1))
    }
  }
  assert.deepEqual(data, original)
})

test('los escalones de estados y recuentos se mantienen aunque coincidan en un píxel', () => {
  const data = series(Array(2000).fill(2))
  data[451].value = 1
  data[503].value = null
  for (const compact of [false, true]) assert.deepEqual(equipmentTrace(data, 200, compact, true), data)
})

test('los porcentajes tienen marcas regulares que contienen todos los valores y el límite', () => {
  assert.deepEqual(equipmentPercentAxis(series([4, 97])).ticks, [0, 25, 50, 75, 100])
  assert.ok(equipmentPercentAxis(series([0.1, 0.3]), 10).ticks.includes(10))
  for (const values of [[0], [100], [47, 47], [99.92, 99.96], [12, 72]]) {
    const { ticks, domain } = equipmentPercentAxis(series(values))
    assert.ok(ticks.length >= 2 && ticks.length <= 5)
    assert.ok(domain[0] >= 0 && domain[1] <= 100)
    assert.ok(values.every(value => domain[0] <= value && domain[1] >= value))
    const step = ticks[1] - ticks[0]
    assert.ok(step > 0 && ticks.every((v, i) => Math.abs(v - ticks[0] - i * step) < 1e-8))
  }
})
